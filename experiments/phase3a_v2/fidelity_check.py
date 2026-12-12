"""Fidelity check: replay the recorded replica timeline of the real 3A runs."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_simulator as rs  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
COMP = ROOT / "experiments/phase3a/comparison"


def timeline_for(decisions: pd.DataFrame, pool: str, origin: float) -> list:
    subset = decisions[decisions.pool == pool].sort_values("timestamp")
    return [((pd.Timestamp(row.timestamp).timestamp() - origin), int(row.current_replicas))
            for row in subset.itertuples(index=False)]


def main():
    tasks = pd.read_json(ROOT / "experiments/phase3a/comparison_tasks.jsonl", lines=True)
    tasks["epoch"] = pd.to_datetime(tasks.created_at, utc=True).astype("int64") // 10**9
    runs = pd.read_csv(COMP / "runs.csv")
    rows = []
    for run in runs.itertuples(index=False):
        start = pd.Timestamp(run.started_at).timestamp()
        end = pd.Timestamp(run.finished_at).timestamp()
        subset = tasks[(tasks.epoch >= start) & (tasks.epoch <= end)].copy()
        if not len(subset):
            continue
        real_wait = (pd.to_datetime(subset.started_at, utc=True) -
                     pd.to_datetime(subset.created_at, utc=True)).dt.total_seconds()
        decisions = pd.read_csv(COMP / f"decisions_{run.controller}_{run.scenario}_r{run.repeat}.csv")
        decisions["timestamp"] = pd.to_datetime(decisions.timestamp, utc=True)
        timeline = {"asr": timeline_for(decisions, "asr", start), "stft": timeline_for(decisions, "stft", start)}
        trace = rs._frame_to_tasks(subset, origin=start)
        sim = rs.Sim(trace, "FIXED", replica_timeline=timeline)
        metrics = sim.run()
        rows.append({
            "run": f"{run.scenario}_r{run.repeat}_{run.controller}",
            "tasks": len(subset),
            "real_p95_wait": round(real_wait.quantile(0.95), 3),
            "sim_p95_wait": metrics["p95_wait_seconds"],
            "real_slo_violation_rate": round(float((real_wait > 20).mean()), 4),
            "sim_slo_violation_rate": metrics["slo_violation_rate"],
            "real_max_wait": round(real_wait.max(), 2),
            "sim_max_wait": metrics["max_wait_seconds"],
            "real_replica_changes": int((decisions.applied == "yes").sum()),
            "sim_replica_capacity_changes": metrics["replica_changes"],
        })
    frame = pd.DataFrame(rows)
    frame["p95_abs_error"] = (frame.sim_p95_wait - frame.real_p95_wait).abs().round(3)
    frame.to_csv(ROOT / "experiments/phase3a_v2/fidelity_check.csv", index=False)
    print(frame.to_string(index=False))
    print("\nmean p95 abs error:", round(frame.p95_abs_error.mean(), 3),
          "| mean SLO-rate abs error:",
          round((frame.sim_slo_violation_rate - frame.real_slo_violation_rate).abs().mean(), 4))


if __name__ == "__main__":
    main()


