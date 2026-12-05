import json
import unittest
from argparse import Namespace
from unittest.mock import patch

import check_hpa_readiness as gate


def result(payload=None, *, code=0, stderr=""):
    return gate.CommandResult(code, json.dumps(payload) if payload is not None else "", stderr)


def fixture_run(shared=True, metric_ok=False, quota_full=True, metrics_api_ok=True):
    def run(binary, *args):
        command = tuple(args)
        if command[:3] == ("get", "apiservice", "v1beta1.metrics.k8s.io"):
            return result({"status": {"conditions": [{"type": "Available", "status": "True"}]}} if metrics_api_ok else {})
        if command[:3] == ("get", "apiservice", "v1beta1.custom.metrics.k8s.io"):
            return result({
                "spec": {"service": {"namespace": "shared-monitoring" if shared else "other-clue", "name": "adapter"}},
                "status": {"conditions": [{"type": "Available", "status": "True"}]},
            })
        if command[:2] == ("get", "--raw"):
            return result(code=1, stderr="could not find the metric") if not metric_ok else result({"items": []})
        if command[:2] == ("get", "deployment"):
            return result({"spec": {"template": {"spec": {"containers": [{"resources": {
                "requests": {"cpu": "100m", "memory": "256Mi"},
                "limits": {"cpu": "300m", "memory": "512Mi"},
            }}]}}}})
        if command[:2] == ("get", "resourcequota"):
            if quota_full:
                hard = {"requests.cpu": "200m", "requests.memory": "1Gi", "limits.cpu": "600m", "limits.memory": "1536Mi", "pods": "8"}
                used = {"requests.cpu": "140m", "requests.memory": "832Mi", "limits.cpu": "600m", "limits.memory": "1440Mi", "pods": "8"}
            else:
                hard = {"requests.cpu": "1", "requests.memory": "4Gi", "limits.cpu": "4", "limits.memory": "8Gi", "pods": "8"}
                used = {"requests.cpu": "100m", "requests.memory": "256Mi", "limits.cpu": "300m", "limits.memory": "512Mi", "pods": "1"}
            return result({"items": [{"status": {"hard": hard, "used": used}}]})
        raise AssertionError(f"unexpected kubectl command: {command}")
    return run


class HpaReadinessTests(unittest.TestCase):
    def setUp(self):
        self.args = Namespace(namespace="other-clue", deployment="other-clue-api", metric="game_business_requests_per_second")

    def test_shared_adapter_missing_metric_and_full_quota_block(self):
        with patch.object(gate, "run_kubectl", side_effect=fixture_run()):
            passed, blocked = gate.check(self.args, ["kubectl"])
        self.assertIn("metrics.k8s.io APIService Available", passed)
        self.assertTrue(any("outside this namespace" in item for item in blocked))
        self.assertTrue(any("quota pods" in item for item in blocked))
        self.assertTrue(any("not queryable" in item for item in blocked))
        self.assertTrue(any("limits.cpu" in item for item in blocked))
        self.assertTrue(any("requests.memory" in item for item in blocked))

    def test_project_local_adapter_metric_and_quota_headroom_pass(self):
        with patch.object(gate, "run_kubectl", side_effect=fixture_run(shared=False, metric_ok=True, quota_full=False)):
            passed, blocked = gate.check(self.args, ["kubectl"])
        self.assertEqual(blocked, [])
        self.assertIn("custom metric game_business_requests_per_second is queryable", passed)
        self.assertTrue(any("APIService registration is cluster-scoped" in item for item in passed))
        self.assertIn("ResourceQuota has room for one additional target Pod", passed)

    def test_missing_metrics_server_blocks(self):
        with patch.object(gate, "run_kubectl", side_effect=fixture_run(metrics_api_ok=False, shared=False, metric_ok=True, quota_full=False)):
            _, blocked = gate.check(self.args, ["kubectl"])
        self.assertTrue(any("metrics.k8s.io APIService is unavailable" in item for item in blocked))

    def test_kubernetes_quantities_compare_across_units(self):
        self.assertEqual(gate.quantity("1", "requests.cpu"), gate.quantity("1000m", "requests.cpu"))
        self.assertEqual(gate.quantity("1Gi", "requests.memory"), gate.quantity("1024Mi", "requests.memory"))


if __name__ == "__main__":
    unittest.main()
