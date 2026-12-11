"""Phase 3E analysis: mechanism attribution across HPA-120, HPA-90, FAST-QUEUE-90."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "experiments/phase3e"
D3 = ROOT / "experiments/phase3d"
WINDOW = 240.0
SLO = 20.0
SEGMENTS_SINGLE = [("high1", 0, 45), ("low1", 45, 135), ("recovery", 135, 240)]
SEGMENTS_DOUBLE = [("high1", 0, 60), ("low1", 60, 125), ("high2", 125, 185), ("low2", 185, 240)]


def phase_of(offset, segments):
    for name, low, high in segments:
        if low <= offset < high:
            return name
    return "drain"


def core_seconds(rep: pd.DataFrame, base_epoch: float) -> tuple[float, float, float]:
    times = pd.to_datetime(rep.timestamp, utc=True).astype("int64") / 1e9
    values = rep.replicas.astype(float).to_numpy()
    start, end = base_epoch, base_epoch + WINDOW
    points = [(max(start, float(t)), v) for t, v in zip(times, values) if float(t) <= end]
    if not points or points[0][0] > start:
        points.insert(0, (start, float(values[0])))
    total = 0.0
    for index in range(len(points) - 1):
        total += (points[index + 1][0] - points[index][0]) * points[index][1]
    total += (end - points[-1][0]) * points[-1][1]
    # replica-seconds at 2 while queue idle (extra idle time) computed by caller
    return round(total, 1), float(values.max()), float(values.min())


def analyse(tag, method, arrivals_path, replicas_path, segments, records) -> dict:
    arrivals = json.loads(Path(arrivals_path).read_text())
    ids = [int(t["task_id"]) for t in arrivals["tasks"] if t.get("task_id")]
    offsets = {int(t["task_id"]): t["scheduled_offset"] for t in arrivals["tasks"] if t.get("task_id")}
    subset = records[records.task_id.isin(ids)].copy()
    subset["offset"] = subset.task_id.map(offsets)
    subset["phase"] = subset.offset.map(lambda value: phase_of(value, segments))
    waits = (subset.started_at - subset.created_at).dt.total_seconds()
    e2e = (subset.finished_at - subset.created_at).dt.total_seconds()
    rep = pd.read_csv(replicas_path)
    core, max_rep, min_rep = core_seconds(rep, arrivals["base_epoch"])
    times = pd.to_datetime(rep.timestamp, utc=True).astype("int64") / 1e9
    changes = int((rep.replicas.diff().fillna(0) != 0).sum())
    high2 = waits[subset.phase == "high2"]
    row = {
        "tag": tag, "method": method, "tasks": int(len(subset)),
        "matched": int(len(subset)), "missing": int(len(ids) - len(subset)),
        "p95_wait": round(float(waits.quantile(0.95)), 3),
        "p95_e2e": round(float(e2e.quantile(0.95)), 3),
        "slo_violations": int((waits > SLO).sum()),
        "slo_violation_rate": round(float((waits > SLO).mean()), 4),
        "allocated_core_seconds": core,
        "max_replicas": int(max_rep), "min_replicas": int(min_rep),
        "replica_changes": changes,
        "high1_p95": round(float(waits[subset.phase == "high1"].quantile(0.95)), 3),
        "high2_p95": None if high2.empty else round(float(high2.quantile(0.95)), 3),
        "high2_violations": None if high2.empty else int((high2 > SLO).sum()),
        "high2_tasks": int(len(high2)),
        "mean_exec": round(float(subset.execution_seconds.mean()), 3),
        "failures": int((subset.status != "succeeded").sum()),
        "max_attempts": int(subset.attempts.max()),
        "retries": int((subset.attempts > 1).sum()),
        "duplicates": int(subset.task_id.duplicated().sum()),
        "replica_seconds_2x": round(sum((times[i + 1] - times[i]) for i in range(len(times) - 1)
                                        if rep.replicas.iloc[i] >= 2 and times[i] < arrivals["base_epoch"] + WINDOW), 1),
    }
    return row


def main():
    records = pd.concat([pd.read_json(D3 / "task_records.csv", lines=False) if False else pd.read_csv(D3 / "task_records.csv"),
                         pd.read_csv(BASE / "task_records.csv")], ignore_index=True).drop_duplicates("task_id")
    records["created_at"] = pd.to_datetime(records.created_at, utc=True)
    records["started_at"] = pd.to_datetime(records.started_at, utc=True)
    records["finished_at"] = pd.to_datetime(records.finished_at, utc=True)
    rows = []
    # Phase 3D reference runs (single burst)
    rows.append(analyse("hpa120_single", "HPA-120", D3 / "runs2/run3_HPA_arrivals.json",
                        D3 / "runs2/run3_HPA_replicas.csv", SEGMENTS_SINGLE, records))
    rows.append(analyse("fq90_single", "FAST-QUEUE-90", D3 / "runs2/run5_FAST-QUEUE2_arrivals.json",
                        D3 / "runs2/run5_FAST-QUEUE2_replicas.csv", SEGMENTS_SINGLE, records))
    windows = pd.read_csv(BASE / "run_windows.csv")
    for run in windows.itertuples(index=False):
        segments = SEGMENTS_SINGLE if "SINGLE" in run.method else SEGMENTS_DOUBLE
        rows.append(analyse(run.tag, run.method, BASE / "runs" / f"{run.tag}_arrivals.json",
                            BASE / "runs" / f"{run.tag}_replicas.csv", segments, records))
    frame = pd.DataFrame(rows)
    frame.to_csv(BASE / "comparison_results.csv", index=False)
    print(frame.to_string(index=False))


if __name__ == "__main__":
    main()
