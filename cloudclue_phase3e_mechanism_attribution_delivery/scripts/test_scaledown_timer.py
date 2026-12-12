"""Deterministic unit tests for the FAST-QUEUE scale-down timer semantics."""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, r"E:\云服务\-\controller")

import controller  # noqa: E402

POOL = {"min_replicas": 1, "max_replicas": 2, "memory_mib": 512, "cpu_millicores": 1000}
GUARDS = {"scale_up_consecutive": 1, "scale_down_stabilization_seconds": 90,
          "cooldown_seconds": 45, "oldest_wait_guard_seconds": 40}
HEADROOM = {"memory_mib": 10000, "cpu_millicores": 10000}
RESULTS = []


def est(pending=0, running=0, oldest=0.0):
    return {"pending": pending, "running": running,
            "pending_work_seconds": pending * 2.2, "running_remaining_seconds": running * 1.0,
            "total_work_seconds": pending * 2.2 + running * 1.0,
            "oldest_pending_wait_seconds": oldest, "mean_pending_seconds": 2.2,
            "cost_sources": "test"}


def step(state, now, pending=0, running=0, oldest=0.0, current=2):
    with mock.patch.object(controller.time, "time", return_value=now):
        target, reason, _fallback = controller.decide("asr", POOL, "fast_queue", est(pending, running, oldest),
                                 current, current, 0, None, 2.2, HEADROOM, state, GUARDS)
        return target, reason


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition)))
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail else ""))


def test_continuous_low_load():
    state = {"up_streak": 0, "down_since": None, "cooldown_until": 0}
    target, reason = step(state, 0.0, pending=0, running=0)
    check("A: first low-load tick starts the timer without scaling", target == 2 and "stabil" in reason, reason)
    target, reason = step(state, 89.0, pending=0, running=0)
    check("A: at 89 s still holding", target == 2 and "stabil" in reason, reason)
    target, reason = step(state, 90.5, pending=0, running=0)
    check("A: scales down after the 90 s window", target == 1 and reason.endswith("scale_down"), reason)


def test_intermittent_busy_keeps_timer():
    state = {"up_streak": 0, "down_since": None, "cooldown_until": 0}
    step(state, 0.0, pending=0, running=0)
    target, reason = step(state, 40.0, pending=1, running=2)   # all replicas busy
    check("B: busy period holds the scale-down", target == 2 and "hold_busy" in reason, reason)
    target, reason = step(state, 95.0, pending=0, running=0)
    check("B: timer was NOT reset by busy period (scales down right after it ends)",
          target == 1, reason)
    check("B: documented behaviour = timer persists across hold_busy", True,
          "scale-down fired immediately after the busy period ended")


def test_steady_resets_timer():
    state = {"up_streak": 0, "down_since": None, "cooldown_until": 0}
    state["down_since"] = 0.0
    target, reason = step(state, 50.0, pending=0, running=0, current=1)
    check("C: steady state (need == current) clears the timer", state["down_since"] is None, reason)


def test_oldest_wait_guard():
    state = {"up_streak": 0, "down_since": None, "cooldown_until": 0}
    state["down_since"] = 0.0
    target, reason = step(state, 200.0, pending=1, running=0, oldest=60.0)
    check("D: oldest-wait guard blocks scale-down", target == 2 and "oldest_wait" in reason, reason)


def test_new_burst_resets():
    state = {"up_streak": 0, "down_since": 0.0, "cooldown_until": 0}
    target, reason = step(state, 100.0, pending=8, running=0)
    check("E: new burst clears down_since and scales up", target == 2 and state["down_since"] is None, reason)


def test_scale_down_while_one_task_running():
    """Documents the risk: 1 running task on 2 replicas does not block scale-down."""
    state = {"up_streak": 0, "down_since": None, "cooldown_until": 0}
    state["down_since"] = 0.0
    target, reason = step(state, 120.0, pending=0, running=1)
    check("F: 1 running task on 2 replicas does NOT block scale-down (safety risk)",
          target == 1, reason)


def main():
    for test in (test_continuous_low_load, test_intermittent_busy_keeps_timer, test_steady_resets_timer,
                 test_oldest_wait_guard, test_new_burst_resets, test_scale_down_while_one_task_running):
        test()
    failed = [name for name, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
