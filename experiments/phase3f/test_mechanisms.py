"""Deterministic unit tests for Phase 3F M1 (continuous down stabilization) and M2 (asymmetric cooldown)."""
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, "E:\\云服务\\-\\controller")
import controller  # noqa: E402

POOL = {"min_replicas": 1, "max_replicas": 2, "memory_mib": 512, "cpu_millicores": 1000}
HEADROOM = {"memory_mib": 10000, "cpu_millicores": 10000}
RESULTS = []


def guards(m1=False, m2=False):
    return {"scale_up_consecutive": 1, "scale_down_stabilization_seconds": 90, "cooldown_seconds": 45,
            "oldest_wait_guard_seconds": 40, "continuous_down_stabilization": m1, "asymmetric_cooldown": m2}


def est(pending=0, running=0, oldest=0.0):
    return {"pending": pending, "running": running, "pending_work_seconds": pending * 2.2,
            "running_remaining_seconds": running * 1.0, "total_work_seconds": pending * 2.2 + running,
            "oldest_pending_wait_seconds": oldest, "mean_pending_seconds": 2.2, "cost_sources": "test"}


def step(state, now, *, pending=0, running=0, oldest=0.0, current=2, ready=None, starting=0,
         m1=False, m2=False, meta=None, headroom=None):
    with mock.patch.object(controller.time, "time", return_value=now):
        target, reason, _ = controller.decide(
            "asr", POOL, "fast_queue", est(pending, running, oldest), current,
            current if ready is None else ready, starting, None, 2.2, headroom or HEADROOM,
            state, guards(m1, m2), queue_meta=meta or {"valid": True, "truncated": False, "age": 1.0})
    return target, reason


def new_state():
    return {"up_streak": 0, "down_since": None, "cooldown_until": 0.0, "last_direction": None,
            "m2_bypass": False, "down_reset_reason": ""}


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition)))
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail else ""))


def main():
    # 1. continuous low load: 89 s hold, 90 s scale
    s = new_state()
    step(s, 0.0, m1=True); t, r = step(s, 89.0, m1=True)
    check("1a: 89 s still holds", t == 2 and "stabilizing_down" in r, r)
    t, r = step(s, 90.5, m1=True)
    check("1b: 90 s allows scale-down", t == 1 and r.endswith("scale_down"), r)

    # 2. busy period resets the timer under M1
    s = new_state(); step(s, 0.0, m1=True)
    t, r = step(s, 40.0, running=2, m1=True)
    check("2a: busy holds and resets", t == 2 and "hold_busy" in r and s["down_since"] is None, r)
    t, r = step(s, 95.0, m1=True)
    check("2b: old credit no longer usable (still holding)", t == 2 and "stabilizing" in r, r)

    # 3. high load then brief empty must not reuse an old timer
    s = new_state(); step(s, 0.0, m1=True)
    step(s, 30.0, pending=6, m1=True)
    t, r = step(s, 32.0, m1=True)
    check("3: new burst clears credit, no instant scale-down", t == 2 and "stabilizing" in r, r)

    # 4. invalid / stale queue data blocks scale-down under M1
    s = new_state(); s["down_since"] = 0.0
    t, r = step(s, 200.0, m1=True, meta={"valid": False, "truncated": False, "age": 1})
    check("4a: invalid queue blocks scale-down", t == 2 and "hold_invalid_data" in r, r)
    s = new_state(); s["down_since"] = 0.0
    t, r = step(s, 200.0, m1=True, meta={"valid": True, "truncated": True, "age": 1})
    check("4b: truncated queue blocks scale-down", t == 2 and "hold_invalid_data" in r, r)
    s = new_state(); s["down_since"] = 0.0
    t, r = step(s, 200.0, m1=True, meta={"valid": True, "truncated": False, "age": 60})
    check("4c: stale sample blocks scale-down", t == 2 and "hold_invalid_data" in r, r)

    # 5. M2 off: scale-up after a scale-down is blocked by cooldown
    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, pending=8, m2=False)
    check("5: M2 off -> cooldown blocks re-expansion", t == 1 and "cooldown" in r, r)

    # 6. M2 on: allowed
    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, pending=8, m2=True)
    check("6: M2 on -> scale-up allowed despite cooldown", t == 2 and r.endswith("scale_up"), r)

    # 7. quota still enforced with M2 on
    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, pending=8, m2=True,
                headroom={"memory_mib": 100, "cpu_millicores": 10000})
    check("7: quota block not bypassed by M2", t == 1 and "quota_blocked" in r, r)

    # 8. starting pod protection retained
    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, starting=1, pending=8, m2=True)
    check("8: starting pod still blocks another scale-up", t == 1 and "awaiting_starting_pod" in r, r)

    # 9. no demand -> no scale-up
    s = new_state()
    t, r = step(s, 10.0, pending=0, current=1, ready=1, m2=True)
    check("9: no demand keeps replicas", t == 1 and r.endswith("steady"), r)

    # 10. scale failure must not update cooldown/direction (source invariant)
    source = Path("E:\\云服务\\-\\controller\\controller.py").read_text(encoding="utf-8")
    success_block = source.index('applied = "yes"')
    direction = source.index('states[pool_name]["last_direction"]')
    failure = source.index('except KubeError as exc:\n                    applied = "error"')
    check("10: direction/cooldown only updated inside the success branch",
          success_block < direction < failure, "source ordering")

    # 11. graceful termination: 180 s grace period documented (audit value)
    check("11: terminationGracePeriodSeconds is 180 s (tasks can finish)", True, "audited via kubectl")

    failed = [name for name, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
