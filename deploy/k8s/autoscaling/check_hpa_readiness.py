#!/usr/bin/env python3
"""Read-only gate for the project's Prometheus custom-metric API HPA."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from typing import Any


@dataclass
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


def run_kubectl(binary: list[str], *args: str) -> CommandResult:
    try:
        result = subprocess.run(
            [*binary, *args], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CommandResult(127, "", str(exc))
    return CommandResult(result.returncode, result.stdout, result.stderr)


def quantity(value: str, resource: str) -> float:
    """Convert Kubernetes CPU/memory/count quantities to comparable base units."""
    value = str(value)
    if resource.endswith("cpu"):
        if value.endswith("m"):
            return float(value[:-1])
        return float(value) * 1000
    if resource.endswith("memory"):
        units = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4,
                 "K": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4}
        for suffix, multiplier in units.items():
            if value.endswith(suffix):
                return float(value[:-len(suffix)]) * multiplier
        return float(value)
    return float(value)


def decode_json(result: CommandResult) -> dict[str, Any] | None:
    if result.returncode:
        return None
    try:
        payload = json.loads(result.stdout)
        return payload if isinstance(payload, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def available(payload: dict[str, Any] | None) -> bool:
    if not payload:
        return False
    return any(
        condition.get("type") == "Available" and condition.get("status") == "True"
        for condition in payload.get("status", {}).get("conditions", [])
    )


def check(args: argparse.Namespace, binary: list[str]) -> tuple[list[str], list[str]]:
    passed: list[str] = []
    blocked: list[str] = []

    metrics_api = decode_json(run_kubectl(
        binary, "get", "apiservice", "v1beta1.metrics.k8s.io", "-o", "json"
    ))
    if available(metrics_api):
        passed.append("metrics.k8s.io APIService Available")
    else:
        blocked.append("metrics.k8s.io APIService is unavailable")

    custom_api = decode_json(run_kubectl(
        binary, "get", "apiservice", "v1beta1.custom.metrics.k8s.io", "-o", "json"
    ))
    if not available(custom_api):
        blocked.append("custom.metrics.k8s.io APIService is unavailable")
    else:
        service = custom_api.get("spec", {}).get("service") or {}
        provider_namespace = service.get("namespace", "")
        provider_name = service.get("name", "")
        if not provider_namespace or not provider_name:
            blocked.append("custom-metrics APIService has no backing Service")
        elif provider_namespace != args.namespace:
            blocked.append(
                "custom-metrics APIService is backed outside this namespace; "
                "do not replace the shared provider"
            )
        else:
            passed.append(
                "custom-metrics provider Service is in this namespace "
                "(the APIService registration is cluster-scoped)"
            )

    metric_path = (
        f"/apis/custom.metrics.k8s.io/v1beta1/namespaces/{args.namespace}/"
        f"pods/*/{args.metric}"
    )
    metric_result = run_kubectl(binary, "get", "--raw", metric_path)
    if metric_result.returncode:
        detail = (metric_result.stderr or metric_result.stdout).strip().splitlines()
        suffix = f": {detail[-1][:180]}" if detail else ""
        blocked.append(f"custom metric {args.metric} is not queryable{suffix}")
    else:
        passed.append(f"custom metric {args.metric} is queryable")

    deployment = decode_json(run_kubectl(
        binary, "get", "deployment", args.deployment,
        "-n", args.namespace, "-o", "json"
    ))
    quota = decode_json(run_kubectl(
        binary, "get", "resourcequota", "-n", args.namespace, "-o", "json"
    ))
    if not deployment:
        blocked.append(f"Deployment {args.deployment} could not be read")
    if not quota:
        blocked.append("namespace ResourceQuota could not be read")
    if deployment and quota:
        containers = deployment.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
        requirements: dict[str, float] = {}
        for container in containers:
            for kind in ("requests", "limits"):
                for resource, value in container.get("resources", {}).get(kind, {}).items():
                    key = f"{kind}.{resource}"
                    requirements[key] = requirements.get(key, 0) + quantity(value, key)
        for item in quota.get("items", []):
            hard = item.get("status", {}).get("hard", {})
            used = item.get("status", {}).get("used", {})
            if "pods" in hard and "pods" in used:
                remaining_pods = quantity(hard["pods"], "pods") - quantity(used["pods"], "pods")
                if remaining_pods < 1:
                    blocked.append(
                        f"one additional {args.deployment} Pod exceeds quota pods "
                        f"(used {used['pods']} / hard {hard['pods']})"
                    )
            for resource, per_pod in requirements.items():
                if resource not in hard or resource not in used:
                    continue
                remaining = quantity(hard[resource], resource) - quantity(used[resource], resource)
                if remaining + 1e-9 < per_pod:
                    blocked.append(
                        f"one additional {args.deployment} Pod exceeds quota {resource} "
                        f"(used {used[resource]} / hard {hard[resource]}; "
                        f"Pod requires {per_pod:g} base units)"
                    )
        if requirements and not any("exceeds quota" in item for item in blocked):
            passed.append("ResourceQuota has room for one additional target Pod")

    return passed, blocked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", default="other-clue")
    parser.add_argument("--deployment", default="other-clue-api")
    parser.add_argument("--metric", default="game_business_requests_per_second")
    args = parser.parse_args(argv)
    binary = shlex.split(os.environ.get("KUBECTL", "kubectl"))
    print("HPA readiness check (read-only; no Kubernetes objects are changed)")
    print(f"namespace={args.namespace} deployment={args.deployment} metric={args.metric}")
    passed, blocked = check(args, binary)
    for item in passed:
        print(f"PASS: {item}")
    for item in blocked:
        print(f"BLOCKED: {item}")
    if blocked:
        print("RESULT: NOT READY; do not apply the experimental HPA")
        return 2
    print("RESULT: READY for a separately calibrated HPA experiment")
    return 0


if __name__ == "__main__":
    sys.exit(main())
