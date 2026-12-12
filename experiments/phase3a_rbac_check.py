"""Verify the controller's namespace-scoped access and the queue endpoint."""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path("/home/ubuntu/cloudclue")
sys.path.insert(0, str(ROOT / "controller"))

import kube  # noqa: E402

token = (ROOT / ".runtime" / "operations.token").read_text().strip()
request = urllib.request.Request("http://10.43.36.183:8000/api/ops/queue")
request.add_header("Authorization", "Bearer " + token)
with urllib.request.urlopen(request, timeout=8) as response:
    payload = json.load(response)
print("queue:", json.dumps({k: payload[k] for k in ("updated_at", "queues", "truncated")}))

client = kube.Kube.from_file(str(ROOT / ".runtime" / "autoscaler-kubeconfig.json"), "cloudclue")
dep = client.deployment("asr-worker")
print("asr-worker replicas:", dep["spec"]["replicas"], "ready:", dep["status"].get("readyReplicas"))
print("stft-worker replicas:", client.deployment("stft-worker")["spec"]["replicas"])
quota = client.quota("cloudclue-budget")
print("quota used/hard limits.memory:", quota["status"]["used"]["limits.memory"],
      "/", quota["status"]["hard"]["limits.memory"])
print("pods:", len(client.pods("app=asr-worker")))

for forbidden, call in (
    ("get secret", lambda: client._request("GET", "/api/v1/namespaces/cloudclue/secrets/cloudclue-db")),
    ("list nodes", lambda: client._request("GET", "/api/v1/nodes")),
    ("get pods in kube-system", lambda: client._request("GET", "/api/v1/namespaces/kube-system/pods")),
    ("scale api (not allowed)", lambda: client.scale("api", 1)),
):
    try:
        call()
        print(f"{forbidden}: UNEXPECTEDLY ALLOWED")
    except kube.KubeError as exc:
        print(f"{forbidden}: denied ({str(exc)[:60]})")
