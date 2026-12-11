"""Corrected Phase 3D statistics (Phase 3D-R1).

Fixes:
  * tasks are matched by task_id from each run's arrivals.json (no time-range
    selection, so no bleed into the next run);
  * phases come from the frozen trace's scheduled_offset, aligned with the
    recorded base_epoch, not from wall-clock guesses;
  * allocated CPU core-seconds integrate the real replica timeline over the
    fixed 240 s window instead of max_replicas * runtime.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments/phase3d"
RUNS = OUT / "runs2"
WINDOW = 240.0
SLO = 20.0
PHASES = [("low", 0.0, 45.0), ("high", 45.0, 135.0), ("recovery", 135.0, 240.0)]


def phase_of(offset: float) -> str:
    for name, low, high in PHASES:
        if low <= offset < high:
            return name
    return "drain"


def load_arrivals(run_id: int, method: str) -> dict:
    path = RUNS / f"run{run_id}_{method}_arrivals.json"
    payload = json.loads(path.read_text())
    tasks = [item for item in payload["tasks"] if item.get("task_id")]
    return {"base_epoch": payload["base_epoch"], "tasks": tasks}


def replica_core_seconds(run_id: int, method: str, base_epoch: float) -> tuple[float, float]:
    path = RUNS / f"run{run_id}_{method}_replicas.csv"
    frame = pd.read_csv(path)
    times = pd.to_datetime(frame.timestamp, utc=True).astype("int64") / 1e9
    values = frame.replicas.astype(float).to_numpy()
    start, end = base_epoch, base_epoch + WINDOW
    points = [(max(start, float(t)), v) for t, v in zip(times, values) if float(t) <= end]
    if not points or points[0][0] > start:
        points.insert(0, (start, float(values[0])))
    total = 0.0
    for index in range(len(points) - 1):
        total += (points[index + 1][0] - points[index][0]) * points[index][1]
    total += (end - points[-1][0]) * points[-1][1]
    return round(total, 1), round(float(values.max()), 0)


def main():
    records = pd.read_csv(OUT / "task_records.csv")
    records["created_at"] = pd.to_datetime(records.created_at, utc=True)
    records["started_at"] = pd.to_datetime(records.started_at, utc=True)
    records["finished_at"] = pd.to_datetime(records.finished_at, utc=True)
    by_id = records.set_index("task_id")

    windows = pd.read_csv(OUT / "run_windows_all.csv")
    seen: dict[int, str] = {}
    audits, rows = [], []
    for run in windows.itertuples(index=False):
        arrivals = load_arrivals(run.run_id, run.method)
        ids = [int(item["task_id"]) for item in arrivals["tasks"]]
        missing = [tid for tid in ids if tid not in by_id.index]
        duplicated = [tid for tid in ids if tid in seen]
        for tid in ids:
            seen.setdefault(tid, f"{run.run_id}:{run.method}")
        subset = by_id.loc[[tid for tid in ids if tid in by_id.index]].copy()
        offsets = pd.Series([item["scheduled_offset"] for item in arrivals["tasks"] if int(item["task_id"]) in subset.index],
                            index=[int(item["task_id"]) for item in arrivals["tasks"] if int(item["task_id"]) in subset.index])
        subset["offset"] = offsets
        subset["phase"] = subset.offset.map(phase_of)
        waits = (subset.started_at - subset.created_at).dt.total_seconds()
        e2e = (subset.finished_at - subset.created_at).dt.total_seconds()
        audits.append({"run_id": run.run_id, "method": run.method, "arrivals": len(ids),
                       "matched": int(len(subset)), "missing": len(missing),
                       "duplicated_across_runs": len(duplicated),
                       "phase_low": int((subset.phase == "low").sum()),
                       "phase_high": int((subset.phase == "high").sum()),
                       "phase_recovery": int((subset.phase == "recovery").sum())})
        core, max_replicas = replica_core_seconds(run.run_id, run.method, arrivals["base_epoch"])
        first_scale = np.nan
        rep = pd.read_csv(RUNS / f"run{run.run_id}_{run.method}_replicas.csv")
        rep_times = pd.to_datetime(rep.timestamp, utc=True).astype("int64") / 1e9
        changes = rep.replicas.diff().fillna(0)
        if (changes != 0).any():
            first_scale = float(rep_times[changes != 0].iloc[0]) - arrivals["base_epoch"] - 45.0
        rows.append({
            "run_id": run.run_id, "method": run.method, "tasks": int(len(subset)),
            "p95_wait": round(float(waits.quantile(0.95)), 3),
            "p95_e2e": round(float(e2e.quantile(0.95)), 3),
            "max_wait": round(float(waits.max()), 3),
            "slo_violations": int((waits > SLO).sum()),
            "slo_violation_rate": round(float((waits > SLO).mean()), 4),
            "allocated_core_seconds_240s": core,
            "max_replicas": int(max_replicas),
            "first_scale_after_high_load_seconds": None if np.isnan(first_scale) else round(first_scale, 1),
            "failures": int((subset.status != "succeeded").sum()),
            "phase_low_tasks": int((subset.phase == "low").sum()),
            "phase_high_tasks": int((subset.phase == "high").sum()),
            "phase_recovery_tasks": int((subset.phase == "recovery").sum()),
            "phase_high_p95": round(float(waits[subset.phase == "high"].quantile(0.95)), 3),
            "phase_high_violations": int((waits[subset.phase == "high"] > SLO).sum()),
            "phase_recovery_p95": round(float(waits[subset.phase == "recovery"].quantile(0.95)), 3),
            "phase_recovery_violations": int((waits[subset.phase == "recovery"] > SLO).sum()),
        })
    pd.DataFrame(audits).to_csv(OUT / "task_id_audit.csv", index=False)
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "comparison_results_corrected.csv", index=False)
    print(pd.DataFrame(audits).to_string(index=False))
    print()
    print(frame.to_string(index=False))


if __name__ == "__main__":
    main()
