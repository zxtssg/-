"""Verify the historical workload facts used by the Phase 3C capacity audit."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def load_jsonl(path: Path) -> pd.DataFrame:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return pd.DataFrame(rows)


def main():
    p2a = load_jsonl(ROOT / "cloudclue_phase2a_delivery/logs/task-records.jsonl")
    p2a["created_at"] = pd.to_datetime(p2a.created_at, utc=True)
    p2b = pd.read_csv(ROOT / "experiments/phase2b/processed/task_records.csv")
    p2b["created_at"] = pd.to_datetime(p2b.created_at, utc=True)
    facts = {}
    facts["phase2a_tasks"] = int(len(p2a))
    facts["phase2b_tasks"] = int(len(p2b))
    facts["total_tasks"] = int(len(p2a) + len(p2b))

    # SLO check on real tasks (queue wait = started - created)
    for label, frame in (("phase2a", p2a), ("phase2b", p2b)):
        wait = (pd.to_datetime(frame.started_at, utc=True) - frame.created_at).dt.total_seconds()
        facts[f"{label}_max_wait"] = round(float(wait.max()), 3)
        facts[f"{label}_p95_wait"] = round(float(wait.quantile(0.95)), 3)
        facts[f"{label}_slo_violations"] = int((wait > 20).sum())

    whisper = p2b[p2b.task_type == "asr"]
    facts["phase2b_whisper_tasks"] = int(len(whisper))
    facts["phase2b_whisper_mean_exec"] = round(float(whisper.execution_seconds.mean()), 3)
    facts["phase2b_window_seconds"] = 7200
    facts["whisper_exec_share_percent"] = round(
        100 * float(whisper.execution_seconds.sum()) / 7200, 2)
    facts["whisper_total_exec_seconds"] = round(float(whisper.execution_seconds.sum()), 1)

    # Phase 3B scaling: all runs scaled to 2 replicas?
    p3b = pd.read_csv(ROOT / "experiments/phase3b/comparison_results.csv")
    facts["phase3b_max_replicas_all_2"] = bool((p3b.max_replicas == 2).all())
    facts["phase3b_runs"] = int(len(p3b))

    # Arrival rate distribution over the 7200 s Phase 2B window
    events = []
    for path in (ROOT / "experiments/phase2b/results-formal").glob("*-api-events.jsonl"):
        events.extend(load_jsonl(path).to_dict("records"))
    events = pd.DataFrame(events)
    events["epoch"] = pd.to_numeric(events["epoch"], errors="coerce").astype("int64")
    times = np.sort(events.epoch.unique())
    facts["phase2b_total_events"] = int(len(events))
    for window in (10, 30, 60):
        counts = []
        start = times.min()
        while start < times.max():
            counts.append(int(((times >= start) & (times < start + window)).sum()))
            start += window
        series = np.array(counts, dtype=float)
        facts[f"arrivals_per_{window}s"] = {
            "mean": round(float(series.mean()), 3),
            "p50": round(float(np.percentile(series, 50)), 2),
            "p95": round(float(np.percentile(series, 95)), 2),
            "max": int(series.max()),
            "rate_per_second_mean": round(float(series.mean() / window), 4),
        }

    # burst structure: consecutive events with <=2 s gaps
    gaps = np.diff(times)
    bursts, current = [], 1
    for gap in gaps:
        if gap <= 2.0:
            current += 1
        else:
            bursts.append(current)
            current = 1
    bursts.append(current)
    bursts = np.array(bursts)
    facts["burst_consecutive_events"] = {
        "max": int(bursts.max()), "p95": float(np.percentile(bursts, 95)), "mean": round(float(bursts.mean()), 2),
        "bursts_total": int(len(bursts)),
    }
    # burst peak rate: max events in any 5 s window
    peak5 = max(int(((times >= t) & (times < t + 5)).sum()) for t in times[::10])
    facts["max_events_per_5s"] = peak5

    (ROOT / "experiments/phase3c/historical_facts.json").write_text(json.dumps(facts, indent=2) + "\n")
    print(json.dumps(facts, indent=2))


if __name__ == "__main__":
    main()

