"""Phase 3D analysis: phase-level metrics for the four methods."""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "experiments/phase3d"
SLO = 20.0
PHASES = [("low", 0, 45), ("high", 45, 135), ("recovery", 135, 240)]


def phase_of(offset):
    for name, start, end in PHASES:
        if start <= offset < end:
            return name
    return "drain"


def main():
    windows = pd.read_csv(OUT / "run_windows.csv")
    tasks = pd.read_csv(OUT / "task_records.csv")
    tasks["created_at"] = pd.to_datetime(tasks.created_at, utc=True)
    tasks["started_at"] = pd.to_datetime(tasks.started_at, utc=True)
    tasks["finished_at"] = pd.to_datetime(tasks.finished_at, utc=True)
    rows = []
    for run in windows.itertuples(index=False):
        start = pd.Timestamp(run.submit_start)
        subset = tasks[(tasks.created_at >= start - pd.Timedelta(seconds=2)) &
                       (tasks.created_at <= pd.Timestamp(run.drain_end) + pd.Timedelta(seconds=120))]
        offsets = (subset.created_at - start).dt.total_seconds()
        waits = (subset.started_at - subset.created_at).dt.total_seconds()
        e2e = (subset.finished_at - subset.created_at).dt.total_seconds()
        for phase, low, high in PHASES + [("drain", 240, 1e6)]:
            mask = (offsets >= low) & (offsets < high)
            if mask.sum() == 0:
                continue
            rows.append({
                "run_id": run.run_id, "method": run.method, "phase": phase,
                "tasks": int(mask.sum()),
                "p95_wait": round(float(waits[mask].quantile(0.95)), 3),
                "p95_e2e": round(float(e2e[mask].quantile(0.95)), 3),
                "slowest_wait": round(float(waits[mask].max()), 3),
                "slo_violations": int((waits[mask] > SLO).sum()),
                "slo_violation_rate": round(float((waits[mask] > SLO).mean()), 4),
                "mean_exec": round(float(subset.execution_seconds[mask].mean()), 3),
                "failures": int((subset.status[mask] != "succeeded").sum()),
            })
        # queue + replica series
        replicas = pd.read_csv(OUT / "runs2" / f"run{run.run_id}_{run.method}_replicas.csv")
        # queue depth reconstructed from real arrival/start timestamps (5 s buckets)
        base = start.timestamp()
        horizon = (pd.Timestamp(run.drain_end).timestamp() - base)
        buckets = []
        for offset in range(0, int(horizon) + 5, 5):
            moment = base + offset
            arrived = int((subset.created_at.astype("int64") // 10**9 <= moment).sum())
            started = int((subset.started_at.astype("int64") // 10**9 <= moment).sum())
            buckets.append(max(0, arrived - started))
        queue = pd.DataFrame({"asr_pending": buckets})
        window_end = pd.Timestamp(run.drain_end).timestamp()
        span = window_end - start.timestamp()
        rows.append({
            "run_id": run.run_id, "method": run.method, "phase": "whole_run",
            "tasks": int(len(subset)),
            "p95_wait": round(float(waits.quantile(0.95)), 3),
            "p95_e2e": round(float(e2e.quantile(0.95)), 3),
            "slowest_wait": round(float(waits.max()), 3),
            "slo_violations": int((waits > SLO).sum()),
            "slo_violation_rate": round(float((waits > SLO).mean()), 4),
            "mean_exec": round(float(subset.execution_seconds.mean()), 3),
            "failures": int((subset.status != "succeeded").sum()),
            "max_pending": int(queue.asr_pending.max()),
            "max_replicas": int(replicas.replicas.max()),
            "replica_changes": int((replicas.replicas.diff().fillna(0) != 0).sum()),
            "window_seconds": round(span, 1),
        })
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "comparison_results.csv", index=False)
    print(frame[frame.phase == "whole_run"].to_string(index=False))
    print()
    print(frame[frame.phase != "whole_run"].groupby(["method", "phase"])[
        ["tasks", "p95_wait", "slo_violations"]].mean().round(2).to_string())


if __name__ == "__main__":
    main()
