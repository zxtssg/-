"""Namespace-only Kubernetes resource exporter for the Phase 2A pre-experiment."""
import json
import os
import re
import ssl
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = os.environ.get("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
PORT = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
NAMESPACE = os.environ.get("POD_NAMESPACE", "cloudclue")
SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")


def get(path):
    request = urllib.request.Request(f"https://{HOST}:{PORT}{path}",
        headers={"Authorization": "Bearer " + (SA / "token").read_text().strip()})
    context = ssl.create_default_context(cafile=str(SA / "ca.crt"))
    with urllib.request.urlopen(request, context=context, timeout=5) as response:
        return json.load(response)


def quantity(value, cpu=False):
    if value is None: return 0.0
    match = re.fullmatch(r"([0-9.]+)([a-zA-Z]*)", str(value))
    if not match: return 0.0
    number, suffix = float(match[1]), match[2]
    if cpu:
        return number * {"": 1, "m": .001, "u": .000001, "n": 1e-9}.get(suffix, 0)
    return number * {"": 1, "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3,
                     "K": 1000, "M": 1000**2, "G": 1000**3}.get(suffix, 0)


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def render():
    pods = get(f"/api/v1/namespaces/{NAMESPACE}/pods")["items"]
    deployments = get(f"/apis/apps/v1/namespaces/{NAMESPACE}/deployments")["items"]
    usage = get(f"/apis/metrics.k8s.io/v1beta1/namespaces/{NAMESPACE}/pods")["items"]
    lines = []
    for pod in pods:
        name = pod["metadata"]["name"]
        if not name.startswith(("api-", "frontend-", "stft-worker-", "asr-worker-", "mysql-0", "prometheus-", "phase2a-kube-exporter-")):
            continue
        spec = pod["spec"]
        statuses = {item["name"]: item for item in pod.get("status", {}).get("containerStatuses", [])}
        for container in spec.get("containers", []):
            cname = container["name"]
            labels = f'pod="{name}",container="{cname}"'
            resources = container.get("resources", {})
            for bound in ("requests", "limits"):
                values = resources.get(bound, {})
                lines.append(f'cloudclue_pod_cpu_{bound}_cores{{{labels}}} {quantity(values.get("cpu"), cpu=True)}')
                lines.append(f'cloudclue_pod_memory_{bound}_bytes{{{labels}}} {quantity(values.get("memory"))}')
            state = statuses.get(cname, {})
            lines.append(f'cloudclue_pod_container_ready{{{labels}}} {int(state.get("ready", False))}')
            started = state.get("state", {}).get("running", {}).get("startedAt")
            pod_start = pod.get("status", {}).get("startTime")
            if started and pod_start:
                lines.append(f'cloudclue_pod_container_start_seconds{{{labels}}} {max(0,stamp(started)-stamp(pod_start))}')
    for item in usage:
        pod = item["metadata"]["name"]
        for container in item.get("containers", []):
            labels = f'pod="{pod}",container="{container["name"]}"'
            lines.append(f'cloudclue_pod_cpu_usage_cores{{{labels}}} {quantity(container["usage"].get("cpu"), cpu=True)}')
            lines.append(f'cloudclue_pod_memory_usage_bytes{{{labels}}} {quantity(container["usage"].get("memory"))}')
    for deployment in deployments:
        name = deployment["metadata"]["name"]
        lines.append(f'cloudclue_deployment_replicas{{deployment="{name}"}} {deployment.get("status", {}).get("replicas", 0)}')
        lines.append(f'cloudclue_deployment_ready_replicas{{deployment="{name}"}} {deployment.get("status", {}).get("readyReplicas", 0)}')
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path != "/metrics":
            self.send_error(404)
            return
        try:
            payload = render().encode()
        except Exception:
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9101), Handler).serve_forever()
