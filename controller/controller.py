"""CloudClue Phase 3A autoscaling controller.

Modes: fixed | queue | history | tara | hybrid, plus `shadow` which evaluates the
TARA policy every cycle and records what it *would* do without touching
Kubernetes. Only the `scale` subresource of the two CloudClue Deployments is
ever patched; the controller never touches the original correction service.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import config as config_module
import policy
from cost_model import CostModel, StftCostModel
from features import MetricsBuffer
from forecast import Forecast
from kube import Kube, KubeError
from workload import estimate
import v2_policy

STOP = {"flag": False}
VERSION = "3f-r1"


def _now() -> float:
    """Monotonic clock for durations so wall-clock jumps cannot forge credits."""
    return time.monotonic()
DECISION_FIELDS = ["timestamp", "mode", "pool", "current_replicas", "ready_replicas", "desired_replicas",
                   "applied", "reason", "pending", "running", "pending_work_seconds",
                   "running_remaining_seconds", "total_work_seconds", "oldest_wait_seconds",
                   "forecast_arrivals_60s", "mean_cost_seconds", "quota_memory_headroom_mib",
                   "quota_cpu_headroom_millicores", "cost_sources", "fallback", "error",
                   "down_since", "down_elapsed_seconds", "down_reset_reason", "last_direction",
                   "cooldown_remaining_seconds", "m2_bypass", "m2_state", "m1_enabled", "m2_enabled"]
EVENT_FIELDS = ["timestamp", "pool", "from_replicas", "to_replicas", "direction", "reason",
                "ready_before", "pending", "running", "oldest_wait_seconds", "total_work_seconds"]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def append_csv(path: str, fields: list, row: dict):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    exists = target.is_file()
    with target.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        if not exists:
            writer.writeheader()
        writer.writerow({key: row.get(key) for key in fields})


class QueueClient:
    def __init__(self, api_url: str, token: str, timeout: float = 8.0):
        self.api_url = api_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def fetch(self) -> dict:
        request = urllib.request.Request(self.api_url + "/api/ops/queue")
        request.add_header("Authorization", "Bearer " + self.token)
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.load(response)


def memory_to_mib(quantity: str) -> float:
    text = str(quantity)
    units = {"Ki": 1 / 1024, "Mi": 1, "Gi": 1024, "K": 1 / 1024, "M": 1, "G": 1024}
    for suffix, factor in units.items():
        if text.endswith(suffix):
            return float(text[:-len(suffix)]) * factor
    return float(text) / (1024 * 1024)


def cpu_to_millicores(quantity: str) -> float:
    text = str(quantity)
    if text.endswith("m"):
        return float(text[:-1])
    return float(text) * 1000.0


def quota_headroom(kube: Kube, name: str, reserve_memory_mib: float, reserve_cpu_m: float) -> dict:
    quota = kube.quota(name)
    hard = quota.get("status", {}).get("hard", {})
    used = quota.get("status", {}).get("used", {})
    memory = memory_to_mib(hard.get("limits.memory", "0")) - memory_to_mib(used.get("limits.memory", "0"))
    cpu = cpu_to_millicores(hard.get("limits.cpu", "0")) - cpu_to_millicores(used.get("limits.cpu", "0"))
    return {"memory_mib": memory - reserve_memory_mib, "cpu_millicores": cpu - reserve_cpu_m}


def reset_down_for_failure(state: dict, reason: str) -> None:
    """M1: an unusable observation must invalidate any accumulated low-load credit."""
    if state.get("down_since") is not None:
        state["down_since"] = None
    state["down_reset_reason"] = reason


def check_sampling_gap(state: dict, tolerance: float) -> None:
    """M1: consecutive valid samples must not be separated by more than `tolerance`."""
    previous = state.get("last_ok_ts")
    if previous is not None and (_now() - previous) > tolerance:
        state["down_since"] = None
        state["down_reset_reason"] = "sampling_gap"


def pod_summary(kube: Kube, deployment: str, namespace: str) -> dict:
    label = f"app={deployment}"
    pods = kube.pods(label)
    ready = sum(1 for pod in pods if any(c.get("type") == "Ready" and c.get("status") == "True"
                                         for c in pod.get("status", {}).get("conditions", [])))
    starting = sum(1 for pod in pods if pod.get("status", {}).get("phase") in ("Pending", "ContainerCreating")
                   ) + sum(1 for pod in pods if pod.get("status", {}).get("phase") == "Running"
                           and not any(c.get("type") == "Ready" and c.get("status") == "True"
                                       for c in pod.get("status", {}).get("conditions", [])))
    return {"pods": len(pods), "ready": ready, "starting": starting}


def slo_target(pool_name: str, tasks: list, current: int, ready: int, starting: int, pool: dict) -> int:
    """MEAN-WORK-V2 candidate selection (reused from Phase 3A-V2-R1)."""
    now = time.time()
    mean = float(pool.get("mean_cost_seconds", 2.2 if pool_name == "asr" else 0.09))
    subset = [t for t in tasks if t.get("task_type") == pool_name]
    pending = [v2_policy.Task(t["task_id"], now - float(t.get("wait_seconds") or 0.0), 0.0, mean, pool_name)
               for t in subset if t.get("status") == "pending"]
    running = [max(0.0, mean - float(t.get("elapsed_seconds") or 0.0))
               for t in subset if t.get("status") == "running"]
    idle = max(0, ready - len(running))
    state = v2_policy.State(now=now, pool=pool_name, pending=pending, running_remaining=running,
                            idle_workers=idle, starting=[now + 6.0] * max(0, starting), capacity=current)
    target, _detail = v2_policy.choose_replicas(state, int(pool.get("min_replicas", 1)),
                                                int(pool.get("max_replicas", 2)), slo=20.0)
    return target


def decide(pool_name: str, pool: dict, mode: str, est: dict, current: int, ready: int, starting: int,
           forecast_arrivals: float | None, mean_cost: float, headroom: dict, state: dict,
           guards: dict, slo_need: int | None = None, queue_meta: dict | None = None) -> tuple[int, str, str]:
    """Return (target_replicas, reason, fallback_flag).

    Two opt-in mechanisms (Phase 3F):
      M1 continuous_down_stabilization: a scale-down credit only accumulates over
         consecutive *valid* low-load observations; any busy/starting/stale state
         resets the timer.
      M2 asymmetric_cooldown: a scale-up that follows a successful scale-down is
         not blocked by the cooldown, while every other direction keeps it.
    With both flags off the behaviour is byte-for-byte the Phase 3E policy.
    """
    policy_mode = "tara" if mode == "shadow" else mode
    if mode == "slo_aware" and slo_need is not None:
        need, label = slo_need, "slo"
    else:
        need, label = policy.desired_replicas(policy_mode, est, pool, current, forecast_arrivals, mean_cost)
    need = policy.clamp(need, pool)
    low = int(pool.get("min_replicas", 1))
    high = int(pool.get("max_replicas", 2))
    m1 = bool(guards.get("continuous_down_stabilization", False))
    m2 = bool(guards.get("asymmetric_cooldown", False))
    meta = queue_meta or {}
    now = _now()
    state["down_reset_reason"] = ""
    state["m2_bypass"] = False
    state["m2_state"] = "none"

    # conservative fallback: a nonsensical workload estimate must not force max replicas
    anomaly = guards.get("work_anomaly_factor", 8) * max(1.0, guards.get("pending_work_cap_seconds", 900))
    fallback = ""
    if est["pending_work_seconds"] > anomaly:
        need = policy.clamp(max(current, 1), pool)
        fallback = "work_estimate_anomaly"
        label = "fallback_anomaly"

    data_invalid = (not meta.get("valid", True)) or bool(meta.get("truncated")) or float(meta.get("age", 0.0)) > 30.0

    def reset_down(reason: str) -> None:
        if state.get("down_since") is not None:
            state["down_reset_reason"] = reason
        state["down_since"] = None

    if m1:
        if need >= current:
            reset_down("need>=current")
        elif data_invalid:
            reset_down("queue_invalid")
        elif starting > 0:
            reset_down("pod_starting")

    # pods already starting: do not stack a second scale-up on top of them
    if starting > 0 and need > current:
        return current, f"{label}:awaiting_starting_pod", fallback

    if need > current:
        state["up_streak"] = state.get("up_streak", 0) + 1
        state["down_since"] = None
        if state["up_streak"] < int(guards.get("scale_up_consecutive", 2)):
            return current, f"{label}:confirming_up({state['up_streak']})", fallback
        cooldown_left = state.get("cooldown_until", 0) - now
        if cooldown_left > 0:
            bypass = m2 and state.get("last_direction") == "down"
            if bypass:
                state["m2_bypass"] = True
                state["m2_state"] = "bypassed"
            else:
                state["m2_state"] = "blocked_by_cooldown"
                return current, f"{label}:cooldown", fallback
        target = min(need, current + 1, high)
        memory_need = float(pool.get("memory_mib", 512)) * (target - current)
        cpu_need = float(pool.get("cpu_millicores", 500)) * (target - current)
        if memory_need > headroom["memory_mib"] or cpu_need > headroom["cpu_millicores"]:
            return current, f"{label}:quota_blocked(mem={headroom['memory_mib']:.0f}MiB,cpu={headroom['cpu_millicores']:.0f}m)", fallback
        return target, f"{label}:scale_up", fallback

    if need < current:
        state["up_streak"] = 0
        if est["oldest_pending_wait_seconds"] > float(guards.get("oldest_wait_guard_seconds", 40)):
            if m1:
                reset_down("oldest_wait")
            return current, f"{label}:hold_oldest_wait", fallback
        if est["running"] >= current:
            if m1:
                reset_down("busy")
            return current, f"{label}:hold_busy", fallback
        if m1 and data_invalid:
            reset_down("queue_invalid")
            return current, f"{label}:hold_invalid_data", fallback
        if state.get("down_since") is None:
            state["down_since"] = now
        if now - state["down_since"] < float(guards.get("scale_down_stabilization_seconds", 90)):
            return current, f"{label}:stabilizing_down", fallback
        if now < state.get("cooldown_until", 0):
            return current, f"{label}:cooldown", fallback
        if starting > 0:
            return current, f"{label}:awaiting_starting_pod", fallback
        return max(low, current - 1), f"{label}:scale_down", fallback

    state["up_streak"] = 0
    if need == current:
        state["down_since"] = None
    return current, f"{label}:steady", fallback

def run(config_path: str):
    config = config_module.load(config_path)
    mode = str(config.get("mode", "shadow"))
    active = mode != "shadow" and bool(config.get("active_confirmation"))
    interval = float(config.get("interval_seconds", 5))
    namespace = config["namespace"]

    token = Path(config["operations_token_file"]).read_text(encoding="utf-8").strip()
    queue_client = QueueClient(config["api_url"], token)
    buffer = MetricsBuffer(config["api_url"])
    kube = Kube.from_file(config["kubeconfig"], namespace)
    cost = CostModel(config["cost_model"]["directory"],
                     {"asr": float(config["cost_model"]["asr_fallback_seconds"]),
                      "asr_cpu": float(config["cost_model"]["asr_fallback_seconds"]) * 0.9})
    stft_path = Path(config["cost_model"]["directory"]) / "stft_exec.json"
    stft = StftCostModel(str(stft_path), float(config["cost_model"]["stft_fallback_seconds"]))
    cost_models = {"asr": cost, "stft": stft}
    forecast = Forecast(config["forecast"]["model_directory"], int(config["forecast"]["horizon_seconds"]))
    guards = config.get("guards", {})
    m1_enabled = bool(guards.get("continuous_down_stabilization", False))
    m2_enabled = bool(guards.get("asymmetric_cooldown", False))
    sampling_tolerance = float(guards.get("sampling_gap_tolerance_seconds", 15.0))
    quota_name = config["resources"]["quota_name"]
    states = {name: {"up_streak": 0, "down_since": None, "cooldown_until": 0.0, "last_direction": None,
                     "m2_bypass": False, "down_reset_reason": "", "m2_state": "none",
                     "last_ok_ts": None} for name in config["pools"]}
    fixed = config.get("fixed_replicas", {})

    import hashlib
    banner = {"event": "start", "version": VERSION,
              "build_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "config_sha256": hashlib.sha256(Path(config_path).read_bytes()).hexdigest(),
              "run_id": config.get("run_id", "unknown"), "mode": mode, "active": active,
              "interval": interval, "m1_enabled": m1_enabled, "m2_enabled": m2_enabled,
              "replicas": {name: [int(pool.get("min_replicas", 1)), int(pool.get("max_replicas", 2))]
                           for name, pool in config["pools"].items()},
              "actions": config["decisions_csv"]}
    print(json.dumps(banner), flush=True)
    cycles = 0
    while not STOP["flag"]:
        started = _now()
        timestamp = now_iso()
        error = ""
        queue_payload, features = {}, None
        queue_fetched_at = 0.0
        try:
            queue_payload = queue_client.fetch()
            queue_fetched_at = _now()
        except Exception as exc:  # noqa: BLE001 - controller must survive API hiccups
            error = f"queue_unavailable:{type(exc).__name__}"
        try:
            buffer.scrape()
            features = buffer.features()
        except Exception as exc:  # noqa: BLE001
            error = (error + f";metrics_unavailable:{type(exc).__name__}").strip(";")

        try:
            headroom = quota_headroom(kube, quota_name, float(config["resources"]["reserve_memory_mib"]),
                                      float(config["resources"]["reserve_cpu_millicores"]))
        except KubeError as exc:
            headroom = {"memory_mib": 0.0, "cpu_millicores": 0.0}
            error = (error + f";quota_unavailable:{exc}").strip(";")

        tasks = queue_payload.get("tasks", []) if queue_payload else []
        queue_failed = "queue_unavailable" in error
        for pool_name, pool in config["pools"].items():
            if queue_failed:
                if m1_enabled:
                    reset_down_for_failure(states[pool_name], "queue_unavailable")
                append_csv(config["decisions_csv"], DECISION_FIELDS, {
                    "timestamp": timestamp, "mode": mode, "pool": pool_name, "applied": "no",
                    "reason": "hold_queue_unavailable", "fallback": "queue_unavailable", "error": error,
                    "down_reset_reason": states[pool_name].get("down_reset_reason", ""),
                    "m1_enabled": m1_enabled, "m2_enabled": m2_enabled})
                continue
            try:
                deployment = kube.deployment(pool["deployment"])
            except KubeError as exc:
                if m1_enabled:
                    reset_down_for_failure(states[pool_name], "deployment_unavailable")
                append_csv(config["decisions_csv"], DECISION_FIELDS, {
                    "timestamp": timestamp, "mode": mode, "pool": pool_name, "error": f"deployment:{exc}",
                    "applied": "no", "fallback": "kube_unavailable",
                    "down_reset_reason": states[pool_name].get("down_reset_reason", ""),
                    "m1_enabled": m1_enabled, "m2_enabled": m2_enabled})
                continue
            current = int(deployment.get("spec", {}).get("replicas", 1))
            ready = int(deployment.get("status", {}).get("readyReplicas") or 0)
            specs = deployment.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [{}])[0]
            pool = dict(pool)
            pool["threads"] = 1
            for env in specs.get("env", []) or []:
                if env.get("name") == "WHISPER_CPU_THREADS":
                    pool["threads"] = int(env.get("value", 1))
            pods = pod_summary(kube, pool["deployment"], namespace)
            est = estimate(pool_name, tasks, cost_models, pool)
            forecast_arrivals = None
            if features is not None:
                kind = f"{pool_name}_arrivals"
                model_name = "B3" if mode == "hybrid" else "B1"
                forecast_arrivals = forecast.predict(kind, model_name, features)
            mean_cost = est["mean_pending_seconds"] or float(config["forecast"]["history_mean_cost_seconds"])
            slo_need = None
            if mode == "slo_aware" and not queue_failed:
                slo_need = slo_target(pool_name, tasks, current, ready, pods["starting"], pool)
            queue_meta = {"valid": bool(queue_payload) and not queue_failed,
                          "truncated": bool(queue_payload.get("truncated")) if queue_payload else False,
                          "age": (_now() - queue_fetched_at) if queue_fetched_at else 999.0}
            if m1_enabled:
                check_sampling_gap(states[pool_name], sampling_tolerance)
                if queue_meta["valid"] and not queue_meta["truncated"]:
                    states[pool_name]["last_ok_ts"] = _now()
            target, reason, fallback = decide(pool_name, pool, mode, est, current, ready, pods["starting"],
                                              forecast_arrivals, mean_cost, headroom, states[pool_name], guards,
                                              slo_need=slo_need, queue_meta=queue_meta)
            applied = "no"
            if active and target != current and not fallback:
                try:
                    kube.scale(pool["deployment"], target)
                    applied = "yes"
                    states[pool_name]["cooldown_until"] = _now() + float(guards.get("cooldown_seconds", 45))
                    states[pool_name]["last_direction"] = "up" if target > current else "down"
                    states[pool_name]["up_streak"] = 0
                    states[pool_name]["down_since"] = None
                    append_csv(config["events_csv"], EVENT_FIELDS, {
                        "timestamp": timestamp, "pool": pool_name, "from_replicas": current,
                        "to_replicas": target, "direction": "up" if target > current else "down",
                        "reason": reason, "ready_before": ready, "pending": est["pending"],
                        "running": est["running"], "oldest_wait_seconds": est["oldest_pending_wait_seconds"],
                        "total_work_seconds": est["total_work_seconds"]})
                except KubeError as exc:
                    applied = "error"
                    reason = f"{reason}:patch_failed:{exc}"
            append_csv(config["decisions_csv"], DECISION_FIELDS, {
                "timestamp": timestamp, "mode": mode, "pool": pool_name, "current_replicas": current,
                "ready_replicas": ready, "desired_replicas": target, "applied": applied, "reason": reason,
                "pending": est["pending"], "running": est["running"],
                "pending_work_seconds": round(est["pending_work_seconds"], 4),
                "running_remaining_seconds": round(est["running_remaining_seconds"], 4),
                "total_work_seconds": round(est["total_work_seconds"], 4),
                "oldest_wait_seconds": round(est["oldest_pending_wait_seconds"], 3),
                "forecast_arrivals_60s": None if forecast_arrivals is None else round(forecast_arrivals, 3),
                "mean_cost_seconds": round(mean_cost, 4),
                "quota_memory_headroom_mib": round(headroom["memory_mib"], 1),
                "quota_cpu_headroom_millicores": round(headroom["cpu_millicores"], 1),
                "cost_sources": est["cost_sources"], "fallback": fallback, "error": error,
                "down_since": None if states[pool_name].get("down_since") is None
                else round(states[pool_name]["down_since"], 1),
                "down_elapsed_seconds": 0.0 if states[pool_name].get("down_since") is None
                else round(_now() - states[pool_name]["down_since"], 1),
                "down_reset_reason": states[pool_name].get("down_reset_reason", ""),
                "last_direction": states[pool_name].get("last_direction"),
                "cooldown_remaining_seconds": round(max(0.0, states[pool_name].get("cooldown_until", 0) - _now()), 1),
                "m2_bypass": states[pool_name].get("m2_bypass", False),
                "m2_state": states[pool_name].get("m2_state", "none"),
                "m1_enabled": bool(guards.get("continuous_down_stabilization", False)),
                "m2_enabled": bool(guards.get("asymmetric_cooldown", False))})
        cycles += 1
        elapsed = _now() - started
        time.sleep(max(0.5, interval - elapsed))
    print(json.dumps({"event": "stop", "cycles": cycles}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--duration", type=int, default=0, help="stop after N seconds (0 = until signal)")
    args = parser.parse_args()

    def stop(*_):
        STOP["flag"] = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if args.duration:
        import threading
        threading.Timer(args.duration, lambda: STOP.update(flag=True)).start()
    run(args.config)


if __name__ == "__main__":
    sys.exit(main())
