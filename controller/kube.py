"""Read-only/minimal Kubernetes REST client for the Phase 3A autoscaler.

Uses the namespace-scoped ServiceAccount token (no admin kubeconfig, no host
credentials). The controller only reads deployments/pods/resourcequotas and
patches the `scale` subresource of the two named Deployments.
"""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request


class KubeError(RuntimeError):
    pass


class Kube:
    def __init__(self, server: str, ca_file: str, token: str, namespace: str, timeout: float = 8.0):
        self.server = server.rstrip("/")
        self.namespace = namespace
        self.timeout = timeout
        self.token = token
        self.context = ssl.create_default_context(cafile=ca_file)

    @classmethod
    def from_file(cls, path: str, namespace: str) -> "Kube":
        spec = json.loads(open(path, encoding="utf-8").read())
        token = open(spec["token_file"], encoding="utf-8").read().strip()
        return cls(spec["server"], spec["ca_file"], token, namespace)

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.server + path, data=data, method=method)
        request.add_header("Authorization", "Bearer " + self.token)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/merge-patch+json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout, context=self.context) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400]
            raise KubeError(f"{method} {path} -> HTTP {exc.code}: {detail}") from None
        except urllib.error.URLError as exc:
            raise KubeError(f"{method} {path} -> {exc.reason}") from None
        return json.loads(raw) if raw else {}

    def deployment(self, name: str) -> dict:
        return self._request("GET", f"/apis/apps/v1/namespaces/{self.namespace}/deployments/{name}")

    def pods(self, label_selector: str) -> list:
        query = urllib.parse.urlencode({"labelSelector": label_selector})
        return self._request("GET", f"/api/v1/namespaces/{self.namespace}/pods?{query}").get("items", [])

    def quota(self, name: str) -> dict:
        return self._request("GET", f"/api/v1/namespaces/{self.namespace}/resourcequotas/{name}")

    def scale(self, name: str, replicas: int) -> dict:
        path = f"/apis/apps/v1/namespaces/{self.namespace}/deployments/{name}/scale"
        return self._request("PATCH", path, {"spec": {"replicas": int(replicas)}})
