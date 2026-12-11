"""Deterministic unit tests for the Phase 3A-V2-R1 simulator (A–F)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy_v2 as v2  # noqa: E402
import replay_simulator as rs  # noqa: E402

RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail else ""))


def test_a():
    state = v2.State(now=0.0, pool="asr", pending=[v2.Task(i, 0.0, 4.0, 4.0) for i in range(5)],
                     running_remaining=[], idle_workers=1, starting=[], capacity=1)
    result = v2.simulate_candidate(state, 2)
    check("A: 2 replicas, 1 idle + 1 starting, 5x4s -> max wait 10s",
          abs(result["max_wait"] - 10.0) < 1e-9, f"got {result['max_wait']}")


def test_b():
    state = v2.State(now=0.0, pool="asr", pending=[v2.Task(i, 0.0, 4.0, 4.0) for i in range(5)],
                     running_remaining=[15.0], idle_workers=0, starting=[], capacity=1)
    result = v2.simulate_candidate(state, 1)
    check("B: busy 15s remaining, 5x4s, 1 replica -> max wait 31s, 3 violations",
          abs(result["max_wait"] - 31.0) < 1e-9 and result["violations"] == 3,
          f"got max={result['max_wait']} violations={result['violations']}")


def test_c():
    state = v2.State(now=0.0, pool="asr", pending=[], running_remaining=[], idle_workers=1,
                     starting=[], capacity=2, queue_ok=False)
    target, detail = v2.choose_replicas(state, 1, 3)
    check("C: queue read failure holds current replicas",
          target == 2 and "queue_unavailable_hold" in detail["reason"], f"got {target} {detail}")


def test_d():
    trace = [rs.TraceTask(1, "asr", 0.0, 30.0, 30.0)]
    sim = rs.Sim(trace, "FIXED")
    sim.run()
    # the long task must complete even though the guard would shrink afterwards
    check("D: scale-down never drops a running task",
          1 in sim.e2e and abs(sim.e2e[1] - 30.0) < 1e-9, f"e2e={sim.e2e}")


def test_e():
    trace = [rs.TraceTask(1, "stft", 0.0, 0.5, 0.4)]
    sim = rs.Sim(trace, "FIXED")
    sim.run()
    asr_running = len(sim.pools["asr"].running)
    stft_busy_recorded = sim.e2e.get(1) is not None
    check("E: STFT task only served by the STFT pool",
          asr_running == 0 and stft_busy_recorded and sim.pools["asr"].capacity == 1,
          f"asr_running={asr_running} e2e={sim.e2e}")


def test_f():
    trace = [rs.TraceTask(1, "asr", 0.0, 2.0, 2.0), rs.TraceTask(2, "asr", 3.0, 2.0, 2.0)]
    timeline = {"asr": [(0.0, 2)], "stft": [(0.0, 1)]}
    a = rs.Sim(trace, "TARA-V2", replica_timeline=timeline)
    b = rs.Sim(trace, "MEAN-WORK-V2", replica_timeline=timeline)
    a.run()
    b.run()
    check("F: identical replica timeline + window -> identical core-seconds",
          abs(a.core_seconds - b.core_seconds) < 1e-9, f"{a.core_seconds} vs {b.core_seconds}")


def main():
    for test in (test_a, test_b, test_c, test_d, test_e, test_f):
        test()
    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
