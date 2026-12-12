"""Decompose the Phase 3A QUEUE scale-up delay from the recorded logs."""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
COMP = ROOT / "experiments/phase3a/comparison"


def first(rows, predicate, column="timestamp"):
    for row in rows:
        if predicate(row):
            return row[column]
    return None


def audit_run(tag: str, tasks: pd.DataFrame, start, end) -> dict:
    decisions = pd.read_csv(COMP / f"decisions_{tag}.csv")
    decisions["timestamp"] = pd.to_datetime(decisions.timestamp, utc=True)
    events_path = COMP / f"events_{tag}.csv"
    events = pd.read_csv(events_path) if events_path.is_file() else pd.DataFrame({"timestamp": []})
    asr = decisions[decisions.pool == "asr"].sort_values("timestamp")
    subset = tasks[(tasks.epoch >= start) & (tasks.epoch <= end)]
    if subset.empty or asr.empty:
        return {}
    first_task = pd.to_datetime(subset.created_at, utc=True).min()
    observation = first(asr.to_dict("records"), lambda r: r["pending"] > 0)
    threshold = first(asr.to_dict("records"), lambda r: r["pending"] >= 2)
    suggestion = first(asr.to_dict("records"), lambda r: "confirming_up" in str(r["reason"]) or "scale_up" in str(r["reason"]))
    applied_row = asr[asr.applied == "yes"]
    applied = applied_row.timestamp.min() if not applied_row.empty else None
    pod_ready = None
    if applied is not None:
        ready_rows = asr[(asr.timestamp >= applied) & (asr.ready_replicas >= 2)]
        pod_ready = ready_rows.timestamp.min() if not ready_rows.empty else None
    claim = None
    if pod_ready is not None:
        started = pd.to_datetime(subset.started_at, utc=True)
        after = subset[started >= pod_ready].sort_values("started_at")
        claim = pd.to_datetime(after.created_at.iloc[0], utc=True) if not after.empty else None
        claim = pd.to_datetime(after.started_at.iloc[0], utc=True) if not after.empty else claim
    scale_event = pd.to_datetime(events.timestamp, utc=True).min() if not events.empty else None
    return {
        "run": tag,
        "first_task_arrival": first_task,
        "queue_reached_threshold(2)": threshold,
        "controller_first_observation": observation,
        "first_scale_suggestion": suggestion,
        "applied_scale_request": applied,
        "k8s_scale_event": scale_event,
        "pod_ready_observed": pod_ready,
        "new_worker_first_claim": claim,
    }


def main():
    tasks = pd.read_json(ROOT / "experiments/phase3a/comparison_tasks.jsonl", lines=True)
    tasks["epoch"] = pd.to_datetime(tasks.created_at, utc=True).astype("int64") // 10**9
    runs = pd.read_csv(COMP / "runs.csv")
    rows = []
    for run in runs.itertuples(index=False):
        if run.controller != "queue":
            continue
        start = pd.Timestamp(run.started_at).timestamp()
        end = pd.Timestamp(run.finished_at).timestamp()
        tag = f"queue_{run.scenario}_r{run.repeat}"
        row = audit_run(tag, tasks, start, end)
        if row:
            rows.append(row)
    frame = pd.DataFrame(rows)
    for column in frame.columns:
        if column != "run":
            frame[column] = pd.to_datetime(frame[column], utc=True, errors="coerce")
    base = frame.first_task_arrival
    parts = {
        "observation_delay": (frame.controller_first_observation - base).dt.total_seconds(),
        "threshold_to_suggestion": (frame.first_scale_suggestion - frame["queue_reached_threshold(2)"]).dt.total_seconds(),
        "suggestion_to_applied": (frame.applied_scale_request - frame.first_scale_suggestion).dt.total_seconds(),
        "applied_to_pod_ready": (frame.pod_ready_observed - frame.applied_scale_request).dt.total_seconds(),
        "pod_ready_to_first_claim": (frame.new_worker_first_claim - frame.pod_ready_observed).dt.total_seconds(),
        "total_arrival_to_ready": (frame.pod_ready_observed - base).dt.total_seconds(),
    }
    for name, series in parts.items():
        frame[name] = series
    frame.to_csv(ROOT / "experiments/phase3b/scaling_delay_breakdown.csv", index=False)
    print(frame.to_string(index=False))
    print("\nmedian delays (s):")
    print(pd.DataFrame(parts).median().round(2).to_string())


if __name__ == "__main__":
    main()


