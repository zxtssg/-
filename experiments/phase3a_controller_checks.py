#!/usr/bin/env python3
"""Offline checks for the Phase 3A controller logic (no cluster, no network)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "controller"))

import config  # noqa: E402
import policy  # noqa: E402
import workload  # noqa: E402


class FakeCost:
    def execution_seconds(self, duration, cpu, threads):
        return (2.0 if duration is None else max(0.5, duration / 10.0), "test")


class FakeStft:
    def execution_seconds(self, interval):
        return (0.1 if interval else 0.09, "test")


def task(kind, status, duration=None, elapsed=0.0, wait=0.0):
    return {"task_type": kind, "status": status, "elapsed_seconds": elapsed, "wait_seconds": wait,
            "input": {} if duration is None else {"audio_duration_seconds": duration,
                                                  "analysis_interval_seconds": duration}}


def main():
    cfg = config.load(str(Path(__file__).resolve().parents[1] / "controller" / "controller_config.yaml"))
    assert cfg["mode"] == "shadow" and cfg["pools"]["asr"]["max_replicas"] == 3
    assert cfg["guards"]["scale_down_stabilization_seconds"] == 90
    models = {"asr": FakeCost(), "stft": FakeStft()}
    pool = cfg["pools"]["asr"]

    empty = workload.estimate("asr", [], models, pool)
    assert empty["pending"] == 0 and empty["total_work_seconds"] == 0
    assert policy.desired_replicas("tara", empty, pool, 1, None, 2.2)[0] == 0

    pending = [task("asr", "pending", 10.0, wait=12)] * 4
    est = workload.estimate("asr", pending, models, pool)
    assert est["pending"] == 4 and abs(est["pending_work_seconds"] - 4.0) < 1e-6, est
    queue_need = policy.desired_replicas("queue", est, pool, 1, None, 2.0)[0]
    tara_need = policy.desired_replicas("tara", est, pool, 1, None, 2.0)[0]
    # 4 cheap tasks (4 s of work) fit in one 25 s drain window: cost-aware TARA
    # keeps one worker while count-based QUEUE asks for two.
    assert queue_need == 2 and tara_need == 1, (queue_need, tara_need)

    # long tasks: cost-aware policy needs more replicas than a pure task count
    long_tasks = [task("asr", "pending", 200.0), task("asr", "pending", 200.0)]
    est_long = workload.estimate("asr", long_tasks, models, pool)
    assert policy.desired_replicas("queue", est_long, pool, 1, None, 2.0)[0] == 1
    assert policy.desired_replicas("tara", est_long, pool, 1, None, 2.0)[0] == 2

    running = [task("asr", "running", 10.0, elapsed=0.9)]
    est = workload.estimate("asr", running, models, pool)
    assert abs(est["running_remaining_seconds"] - 0.1) < 1e-6, est

    overdue = [task("asr", "running", 10.0, elapsed=5.0)]
    est = workload.estimate("asr", overdue, models, pool)
    assert est["running_remaining_seconds"] == 0.0

    big = [task("asr", "pending", 60.0)] * 30
    est = workload.estimate("asr", big, models, pool)
    assert policy.desired_replicas("tara", est, pool, 1, None, 2.0)[0] >= 3
    assert policy.clamp(9, pool) == 3

    # guards: oldest waiting task must block a scale-down
    state = {"up_streak": 0, "down_since": None, "cooldown_until": 0}
    est = workload.estimate("asr", [task("asr", "pending", 10.0, wait=120)], models, pool)
    target, reason, _ = __import__("controller").decide("asr", pool, "tara", est, 2, 2, 0, None, 2.0,
                                                        {"memory_mib": 9999, "cpu_millicores": 9999},
                                                        state, cfg["guards"])
    assert target == 2 and "oldest_wait" in reason, (target, reason)

    # guards: quota blocks scale-up (30 s of work needs 2 workers)
    state = {"up_streak": 1, "down_since": None, "cooldown_until": 0}
    est = workload.estimate("asr", [task("asr", "pending", 10.0)] * 30, models, pool)
    target, reason, _ = __import__("controller").decide("asr", pool, "tara", est, 1, 1, 0, None, 2.0,
                                                        {"memory_mib": 100, "cpu_millicores": 9999},
                                                        state, cfg["guards"])
    assert target == 1 and "quota_blocked" in reason, (target, reason)

    print("controller logic checks passed")


if __name__ == "__main__":
    main()
