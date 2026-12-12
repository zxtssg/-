"""Phase 3B-Pilot metrics from real run windows and task records."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "experiments/phase3b"
SLO = 20.0
WINDOW = 150.0


def replica_seconds(decisions: pd.DataFrame, start: float, end: float) -> float:
    subset = decisions[decisions.pool == "asr"].sort_values("timestamp")
    if subset.empty:
        return 0.0
    times = [start] + [ts.timestamp() for ts in subset.timestamp] + [end]
    caps = [int(subset.current_replicas.iloc[0])] + list(subset.current_replicas.astype(int)) + [int(subset.current_replicas.iloc[-1])]
    total = 0.0
    for index in range(len(times) - 1):
        span = max(0.0, min(times[index + 1], end) - max(times[index], start))
        total += span * caps[index]
    return total


def main():
    manifest = pd.read_csv(OUT / "experiment_manifest.csv")
    tasks = pd.read_json(OUT / "pilot_tasks.jsonl", lines=True)
    tasks["created_at"] = pd.to_datetime(tasks.created_at, utc=True)
    rows = []
    for run in manifest.itertuples(index=False):
        start = pd.Timestamp(run.started_at)
        end = pd.Timestamp(run.finished_at)
        ids = [int(v) for v in str(run.submitted).replace('asr', ' ').replace('stft', ' ').replace('{',' ').replace('}',' ').replace(':',' ').replace('[',' ').replace(']',' ').replace(',',' ').split() if v.isdigit()]
        subset = tasks[tasks.task_id.isin(ids)].copy()
        decisions_path = OUT / "runs" / f"{run.scenario}_{run.mode}_r{run.repeat}_decisions.csv"
        events_path = OUT / "runs" / f"{run.scenario}_{run.mode}_r{run.repeat}_events.csv"
        decisions = pd.read_csv(decisions_path)
        decisions["timestamp"] = pd.to_datetime(decisions.timestamp, utc=True)
        events = pd.read_csv(events_path) if events_path.is_file() else pd.DataFrame()
        asr = decisions[decisions.pool == "asr"].sort_values("timestamp")
        waits = (pd.to_datetime(subset.started_at, utc=True) - subset.created_at).dt.total_seconds()
        e2e = (pd.to_datetime(subset.finished_at, utc=True) - subset.created_at).dt.total_seconds()
        window_start = start.timestamp()
        window_end = window_start + WINDOW
        allocated = replica_seconds(decisions, window_start, window_end)
        # first scale-up decision (event timestamp) and pod ready observation
        first_scale = pd.to_datetime(events.timestamp, utc=True).min() if not events.empty else pd.NaT
        first_task = subset.created_at.min()
        pod_ready = pd.NaT
        if not asr.empty:
            up = asr[(asr.applied == "yes") & (asr.desired_replicas > asr.current_replicas)]
            if not up.empty:
                after = asr[(asr.timestamp >= up.timestamp.min()) & (asr.ready_replicas >= 2)]
                pod_ready = after.timestamp.min() if not after.empty else pd.NaT
        rows.append({
            "run_id": run.run_id, "scenario": run.scenario, "mode": run.mode,
            "tasks": len(subset),
            "success_rate": round(float((subset.status == "succeeded").mean()), 4) if len(subset) else None,
            "p95_wait_seconds": round(float(np.percentile(waits, 95)), 3) if len(waits) else None,
            "p95_e2e_seconds": round(float(np.percentile(e2e, 95)), 3) if len(e2e) else None,
            "slo_violation_count": int((waits > SLO).sum()),
            "slo_violation_rate": round(float((waits > SLO).mean()), 4) if len(waits) else None,
            "asr_allocated_core_seconds_150s": round(allocated, 1),
            "actual_cpu_core_seconds": round(float(subset.cpu_time_seconds.sum()), 3),
            "throughput_tasks_per_second": (round(len(subset) / ((pd.to_datetime(subset.finished_at, utc=True).max() - first_task).total_seconds() or 1), 4)
                                            if len(subset) > 1 else None),
            "first_scale_event_utc": None if pd.isna(first_scale) else first_scale.isoformat(),
            "seconds_first_task_to_scale": (round((first_scale - first_task).total_seconds(), 2)
                                            if not pd.isna(first_scale) and pd.notna(first_task) else None),
            "pod_ready_utc": None if pd.isna(pod_ready) else pod_ready.isoformat(),
            "seconds_scale_to_pod_ready": (round((pod_ready - first_scale).total_seconds(), 2)
                                           if not pd.isna(pod_ready) and not pd.isna(first_scale) else None),
            "replica_changes": int(len(events)),
            "max_replicas": int(asr.current_replicas.max()) if not asr.empty else None,
            "attempts_max": int(subset.attempts.max()) if len(subset) else None,
            "retries": int((subset.attempts > 1).sum()),
            "duplicate_task_ids": int(subset.task_id.duplicated().sum()),
            "window_start": run.started_at, "window_end": run.finished_at,
        })
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "comparison_results.csv", index=False)
    print(frame.to_string(index=False))
    print()
    print(frame.groupby(["scenario", "mode"])[["p95_wait_seconds", "slo_violation_rate",
                                               "asr_allocated_core_seconds_150s"]].mean().round(3).to_string())


if __name__ == "__main__":
    main()

