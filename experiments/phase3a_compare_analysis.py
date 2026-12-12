"""Compare QUEUE vs TARA runs from real task timings and controller decisions."""
import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

SLO_WAIT_SECONDS = 20.0


def load_tasks(path: Path) -> pd.DataFrame:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            rows.append(json.loads(line))
    frame = pd.DataFrame(rows)
    for column in ("created_at", "started_at", "finished_at"):
        frame[column] = pd.to_datetime(frame[column], utc=True, errors="coerce")
    frame["wait_seconds"] = (frame["started_at"] - frame["created_at"]).dt.total_seconds()
    frame["e2e_seconds"] = (frame["finished_at"] - frame["created_at"]).dt.total_seconds()
    return frame


def replica_seconds(decisions: pd.DataFrame, start, end, pool: str) -> float:
    subset = decisions[(decisions.pool == pool) & (decisions.timestamp >= start) & (decisions.timestamp <= end)]
    if subset.empty:
        return 0.0
    subset = subset.sort_values("timestamp")
    total = 0.0
    times = list(subset.timestamp)
    counts = list(subset.current_replicas)
    for index in range(len(times) - 1):
        span = (times[index + 1] - times[index]).total_seconds()
        total += span * counts[index]
    total += (end - times[-1]).total_seconds() * counts[-1]
    return max(0.0, total)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", default="experiments/phase3a/comparison/runs.csv")
    parser.add_argument("--tasks", default="experiments/phase3a/comparison_tasks.jsonl")
    parser.add_argument("--comparison-dir", default="experiments/phase3a/comparison")
    parser.add_argument("--out", default="experiments/phase3a/preliminary_comparison.csv")
    args = parser.parse_args()
    runs = pd.read_csv(args.runs)
    tasks = load_tasks(Path(args.tasks))
    comparison = Path(args.comparison_dir)

    decisions = {}
    for controller in ("queue", "tara"):
        frames = []
        for path in sorted(comparison.glob(f"decisions_{controller}*.csv")):
            frame = pd.read_csv(path)
            if not frame.empty:
                frames.append(frame)
        if not frames:
            raise SystemExit(f"no decision logs for {controller}")
        frame = pd.concat(frames, ignore_index=True)
        frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True)
        decisions[controller] = frame

    rows = []
    for run in runs.itertuples(index=False):
        start = pd.Timestamp(run.started_at)
        end = pd.Timestamp(run.finished_at)
        raw_ids = re.findall(r"\d+", str(run.submitted))
        task_ids = [int(value) for value in raw_ids]
        subset = tasks[tasks.task_id.isin(task_ids)].copy()
        pool_decisions = decisions[run.controller]
        asr_seconds = replica_seconds(pool_decisions, start, end, "asr")
        stft_seconds = replica_seconds(pool_decisions, start, end, "stft")
        scaled = pool_decisions[(pool_decisions.pool == "asr") & (pool_decisions.timestamp >= start) &
                                (pool_decisions.timestamp <= end)]
        max_replicas = int(scaled.current_replicas.max()) if not scaled.empty else 0
        first_task = subset.created_at.min()
        scale_up = None
        if not scaled.empty and max_replicas > 1:
            two = scaled[scaled.current_replicas > 1]
            if not two.empty and pd.notna(first_task):
                scale_up = (two.timestamp.min() - first_task).total_seconds()
        waits = subset.wait_seconds.dropna()
        rows.append({
            "run_id": run.run_id, "controller": run.controller, "scenario": run.scenario,
            "repeat": run.repeat, "tasks": len(subset),
            "success_rate": float((subset.status == "succeeded").mean()) if len(subset) else None,
            "p50_wait_seconds": float(np.percentile(waits, 50)) if len(waits) else None,
            "p95_wait_seconds": float(np.percentile(waits, 95)) if len(waits) else None,
            "max_wait_seconds": float(waits.max()) if len(waits) else None,
            "p95_end_to_end_seconds": float(np.percentile(subset.e2e_seconds.dropna(), 95)) if len(subset) else None,
            "throughput_tasks_per_second": None,
            "cpu_core_seconds": float(subset.cpu_time_seconds.sum()),
            "asr_replica_seconds": round(asr_seconds, 1),
            "stft_replica_seconds": round(stft_seconds, 1),
            "reserved_core_seconds": round(asr_seconds * 1.0 + stft_seconds * 0.5, 1),
            "max_asr_replicas": max_replicas,
            "scale_up_after_task_seconds": scale_up,
            "slo_violation_rate": float((waits > SLO_WAIT_SECONDS).mean()) if len(waits) else None,
            "slo_wait_threshold_seconds": SLO_WAIT_SECONDS,
            "task_ids": ";".join(str(task_id) for task_id in task_ids),
        })
        index = len(rows) - 1
        if len(subset) and pd.notna(subset.finished_at.max()) and pd.notna(first_task):
            span = (subset.finished_at.max() - first_task).total_seconds()
            rows[index]["throughput_tasks_per_second"] = round(len(subset) / span, 4) if span > 0 else None
        rows[index]["completion_span_seconds"] = (
            None if pd.isna(subset.finished_at.max()) or pd.isna(first_task)
            else round((subset.finished_at.max() - first_task).total_seconds(), 2))

    result = pd.DataFrame(rows)
    result.to_csv(args.out, index=False)
    summary = result.groupby("controller")[["p95_wait_seconds", "p95_end_to_end_seconds",
                                            "cpu_core_seconds", "reserved_core_seconds",
                                            "slo_violation_rate", "max_asr_replicas"]].mean().round(3)
    print(summary.to_string())
    print(json.dumps({"runs": len(result), "slo_threshold": SLO_WAIT_SECONDS}))


if __name__ == "__main__":
    main()
