"""Phase 3F-R1 unit tests: M1/M2 behaviour, logging and failure paths (run on the deployed build)."""
import sys
from unittest import mock

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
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


def new_state():
    return {"up_streak": 0, "down_since": None, "cooldown_until": 0.0, "last_direction": None,
            "m2_bypass": False, "down_reset_reason": "", "m2_state": "none", "last_ok_ts": None}


def step(state, now, *, pending=0, running=0, oldest=0.0, current=2, ready=None, starting=0,
         m1=False, m2=False, meta=None, headroom=None):
    with mock.patch.object(controller, "_now", return_value=now):
        target, reason, _ = controller.decide(
            "asr", POOL, "fast_queue", est(pending, running, oldest), current,
            current if ready is None else ready, starting, None, 2.2, headroom or HEADROOM,
            state, guards(m1, m2), queue_meta=meta or {"valid": True, "truncated": False, "age": 1.0})
    return target, reason


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition)))
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail else ""))


def main():
    s = new_state(); step(s, 0.0, m1=True); t, r = step(s, 89.0, m1=True)
    check("1. 89 s holds", t == 2 and "stabilizing" in r, r)
    t, r = step(s, 90.5, m1=True)
    check("2. 90 s allows scale-down", t == 1 and r.endswith("scale_down"), r)

    s = new_state(); step(s, 0.0, m1=True)
    t, r = step(s, 40.0, running=2, m1=True)
    check("3. busy resets the credit (M1)", t == 2 and "hold_busy" in r and s["down_since"] is None, r)
    t, r = step(s, 95.0, m1=True)
    check("4. stale credit unusable after reset", t == 2 and "stabilizing" in r, r)

    s = new_state(); step(s, 0.0, m1=True); step(s, 30.0, pending=6, m1=True)
    t, r = step(s, 32.0, m1=True)
    check("5. burst after low load cannot reuse credit", t == 2 and "stabilizing" in r, r)

    s = new_state(); s["down_since"] = 0.0
    t, r = step(s, 200.0, m1=True, meta={"valid": False, "truncated": False, "age": 1})
    check("6. invalid queue blocks scale-down", t == 2 and "hold_invalid_data" in r, r)
    s = new_state(); s["down_since"] = 0.0
    t, r = step(s, 200.0, m1=True, meta={"valid": True, "truncated": True, "age": 1})
    check("7. truncated queue blocks scale-down", t == 2 and "hold_invalid_data" in r, r)
    s = new_state(); s["down_since"] = 0.0
    t, r = step(s, 200.0, m1=True, meta={"valid": True, "truncated": False, "age": 60})
    check("8. stale sample blocks scale-down", t == 2 and "hold_invalid_data" in r, r)

    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, pending=8, m2=False)
    check("9. M2 off: cooldown blocks re-expansion", t == 1 and "cooldown" in r, r)

    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, pending=8, m2=True)
    check("10. M2 on: bypass allowed and logged", t == 2 and r.endswith("scale_up")
          and s["m2_bypass"] is True and s["m2_state"] == "bypassed", f"{r} {s['m2_state']}")
    with mock.patch.object(controller, "_now", return_value=55.0):
        controller.decide("asr", POOL, "fast_queue", est(0), 2, 2, 0, None, 2.2, HEADROOM, s, guards(False, True))
    check("11. M2 flag does not leak into the next cycle", s["m2_bypass"] is False and s["m2_state"] == "none",
          s["m2_state"])

    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, pending=8, m2=True,
                headroom={"memory_mib": 100, "cpu_millicores": 10000})
    check("12. quota still blocks after bypass", t == 1 and "quota_blocked" in r, r)

    s = new_state(); s.update({"last_direction": "down", "cooldown_until": 100.0})
    t, r = step(s, 50.0, current=1, ready=1, starting=1, pending=8, m2=True)
    check("13. starting pod still blocks another scale-up", t == 1 and "awaiting_starting_pod" in r, r)

    s = new_state(); t, r = step(s, 10.0, current=1, ready=1, m2=True)
    check("14. no demand keeps replicas", t == 1 and r.endswith("steady"), r)

    s = new_state(); step(s, 0.0, m1=True); step(s, 10.0, running=2, m1=True)
    first_reason = s["down_reset_reason"]
    step(s, 15.0, m1=True)
    check("15. reset event is reported once, not repeated", first_reason == "busy" and s["down_reset_reason"] == "",
          f"first={first_reason} next={s['down_reset_reason']}")

    s = new_state(); s["down_since"] = 0.0
    t, r = step(s, 200.0, starting=1, m1=True)
    check("16. Running-but-not-Ready pod resets the credit", s["down_since"] == 200.0
          and s["down_reset_reason"] == "pod_starting", str(s["down_since"]))

    # 17-18: run-level failure paths via the shared helper used by run()
    s = new_state(); s["down_since"] = 100.0
    with mock.patch.object(controller, "_now", return_value=200.0):
        controller.reset_down_for_failure(s, "queue_unavailable")
    check("17. queue failure clears the M1 credit", s["down_since"] is None
          and s["down_reset_reason"] == "queue_unavailable", s["down_reset_reason"])
    s = new_state(); s["down_since"] = 100.0
    with mock.patch.object(controller, "_now", return_value=200.0):
        controller.reset_down_for_failure(s, "deployment_unavailable")
    check("18. deployment failure clears the M1 credit", s["down_since"] is None
          and s["down_reset_reason"] == "deployment_unavailable", s["down_reset_reason"])

    s = new_state(); s["last_ok_ts"] = 0.0; s["down_since"] = 0.0
    with mock.patch.object(controller, "_now", return_value=100.0):
        controller.check_sampling_gap(s, tolerance=15.0)
    check("19. long sampling gap resets the credit", s["down_since"] is None
          and s["down_reset_reason"] == "sampling_gap", s["down_reset_reason"])

    # 20: both flags off keeps the original decisions
    s = new_state(); t1, r1 = step(s, 0.0, current=2)
    s2 = new_state(); t2, r2 = step(s2, 0.0, current=1, ready=1, pending=4)
    check("20. flags off reproduces the original policy", t1 == 2 and t2 == 2 and "scale_up" in r2, f"{r1} / {r2}")

    failed = [name for name, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
