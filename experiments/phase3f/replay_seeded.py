"""Targeted historical replay with state seeded from the audited Phase 3E timeline."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, "E:\\云服务\\-\\controller")
import controller  # noqa: E402

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "phase3e" / "runs" / "fq_decisions.csv"
POOL = {"min_replicas": 1, "max_replicas": 2, "memory_mib": 512, "cpu_millicores": 1000}
HEADROOM = {"memory_mib": 1376, "cpu_millicores": 3400}


def est(row):
    return {"pending": int(row.pending), "running": int(row.running),
            "pending_work_seconds": float(row.pending_work_seconds or 0),
            "running_remaining_seconds": float(row.running_remaining_seconds or 0),
            "total_work_seconds": float(row.total_work_seconds or 0),
            "oldest_pending_wait_seconds": float(row.oldest_wait_seconds or 0),
            "mean_pending_seconds": float(row.mean_cost_seconds or 2.2), "cost_sources": "replay"}


def main():
    frame = pd.read_csv(SRC)
    asr = frame[frame.pool == "asr"].reset_index(drop=True)
    asr["ts"] = pd.to_datetime(asr.timestamp, utc=True)
    base = asr.ts.min()
    asr["t"] = (asr.ts - base).dt.total_seconds()
    variants = {"A_original": (False, False), "B_m1": (True, False),
                "C_m2": (False, True), "D_m1_m2": (True, True)}
    rows, summary = [], []
    for name, (m1, m2) in variants.items():
        state = {"up_streak": 0, "down_since": None, "cooldown_until": 0.0, "last_direction": None,
                 "m2_bypass": False, "down_reset_reason": ""}
        guards = {"scale_up_consecutive": 1, "scale_down_stabilization_seconds": 90,
                  "cooldown_seconds": 45, "oldest_wait_guard_seconds": 40,
                  "continuous_down_stabilization": m1, "asymmetric_cooldown": m2}
        first = None
        for index, row in asr.iterrows():
            if row.t < 60.0:
                # seed the timer exactly as recorded: low-load period started at 66 s
                state["down_since"] = float(row.t) if row.t >= 66.0 else None
            target, reason, _ = controller.decide(
                "asr", POOL, "fast_queue", est(row), int(row.current_replicas), int(row.ready_replicas),
                0, None, 2.2, HEADROOM, state, guards,
                queue_meta={"valid": True, "truncated": False, "age": 1.0})
            recorded = int(row.desired_replicas)
            diverged = first is not None or target != recorded
            if first is None and target != recorded:
                first = {"variant": name, "t_seconds": round(float(row.t), 1),
                         "recorded_target": recorded, "new_target": target,
                         "recorded_reason": row.reason, "new_reason": reason}
            rows.append({"variant": name, "t_seconds": round(float(row.t), 1),
                         "current": int(row.current_replicas), "pending": int(row.pending),
                         "running": int(row.running), "oldest_wait": float(row.oldest_wait_seconds or 0),
                         "recorded_target": recorded, "new_target": target,
                         "recorded_reason": row.reason, "new_reason": reason,
                         "diverged": diverged})
        summary.append(first or {"variant": name, "t_seconds": None, "recorded_target": None,
                                 "new_target": None, "recorded_reason": "no divergence",
                                 "new_reason": ""})
    pd.DataFrame(rows).to_csv(HERE / "historical_decision_replay.csv", index=False)
    pd.DataFrame(summary).to_csv(HERE / "historical_replay_summary.csv", index=False)
    print(pd.DataFrame(summary).to_string(index=False))


if __name__ == "__main__":
    main()
