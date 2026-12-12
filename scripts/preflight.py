"""Preflight: verify the controller's projected-token credentials with read + server dry-run."""
import json
import sys
from pathlib import Path

ROOT = Path("/home/ubuntu/cloudclue")
sys.path.insert(0, str(ROOT / "controller"))
import kube  # noqa: E402


def main():
    client = kube.Kube.from_file(str(ROOT / ".runtime" / "autoscaler-kubeconfig.json"), "cloudclue")
    deployment = client.deployment("asr-worker")
    print("read deployment ok: replicas =", deployment["spec"]["replicas"],
          "ready =", deployment["status"].get("readyReplicas"))
    path = f"/apis/apps/v1/namespaces/cloudclue/deployments/asr-worker/scale?dryRun=All"
    result = client._request("PATCH", path, {"spec": {"replicas": 1}})
    print("dry-run scale patch ok: would set replicas =", result["spec"]["replicas"])
    for label, call in (
        ("read secret", lambda: client._request("GET", "/api/v1/namespaces/cloudclue/secrets/cloudclue-db")),
        ("list nodes", lambda: client._request("GET", "/api/v1/nodes")),
    ):
        try:
            call()
            print(f"{label}: UNEXPECTEDLY ALLOWED")
        except kube.KubeError as exc:
            print(f"{label}: denied ({str(exc)[:50]})")
    print(json.dumps({"preflight": "ok"}))


if __name__ == "__main__":
    main()
