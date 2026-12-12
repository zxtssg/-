"""Replay the Phase 3E recorded FAST-QUEUE states under M1/M2 variants.

State is reconstructed from the recorded decision rows (current replicas,
pending, running, oldest wait). The replay stops at the first divergence from the
recorded target, because after that point the recorded states belong to a
different trajectory and cannot be treated as the modified policy's states.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, "E:\\云服务\\-\\controller")
import controller  # noqa: E402

SRC = Path("E:\\云服务-\\experiments\\phase3e\\runs\\fq_decisions.csv".replace("\\云服务-\\", "\\云服务\\-\\"))
POOL = {"min_replicas": 1, "max_replicas": 2, "memory_mib": 512, "cpu_millicores": 1000}
HEADROOM = {"memory_mib": 10000, "cpu_millicores": 10000}
VARIANTS = {"A_fastqueue": (False, False), "B_m1": (True, False),
            "C_m2": (False, True), "D_m1_m2": (True, True)}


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
    rows = []
    first_full = None
    for name, (m1, m2) in VARIANTS.items():
        state = {"up_streak": 0, "down_since": None, "cooldown_until": 0.0, "last_direction": None,
                 "m2_bypass": False, "down_reset_reason": ""}
        guards = {"scale_up_consecutive": 1, "scale_down_stabilization_seconds": 90,
                  "cooldown_seconds": 45, "oldest_wait_guard_seconds": 40,
                  "continuous_down_stabilization": m1, "asymmetric_cooldown": m2}
        diverged = None
        for index, row in asr.iterrows():
            target, reason, _ = controller.decide(
                "asr", POOL, "fast_queue", est(row), int(row.current_replicas), int(row.ready_replicas),
                0, None, 2.2, HEADROOM, state, guards, queue_meta={"valid": True, "truncated": False, "age": 1.0})
            recorded = int(row.desired_replicas)
            if diverged is None and target != recorded:
                diverged = index
            rows.append({"variant": name, "index": index, "recorded_target": recorded, "new_target": target,
                         "new_reason": reason, "recorded_reason": row.reason,
                         "pending": int(row.pending), "running": int(row.running),
                         "oldest_wait": row.oldest_wait_seconds,
                         "diverged": bool(diverged is not None and index >= diverged)})
        if diverged is not None and first_full is None:
            first_full = (name, diverged)
    out = pd.DataFrame(rows)
    out.to_csv(Path(__file__).resolve().parent / "historical_decision_replay.csv", index=False)
    print(f"rows={len(asr)}")
    for name in VARIANTS:
        subset = out[out.variant == name]
        diff = subset[subset.recorded_target != subset.new_target]
        print(name, "first divergence:", None if diff.empty else int(diff.index[0]),
              "divergent steps:", len(diff))
        if not diff.empty:
            print("  first:", diff.iloc[0].to_dict())


if __name__ == "__main__":
    main()
