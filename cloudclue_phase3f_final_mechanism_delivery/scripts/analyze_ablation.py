"""Phase 3F ablation analysis: A/B/C/D on two bursts + D on single burst."""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "experiments/phase3f"
D3 = ROOT / "experiments/phase3d"
SLO = 20.0
WINDOW = 240.0
TWO_BURST = [("high1", 0, 60), ("low1", 60, 125), ("high2", 125, 185), ("low2", 185, 240)]
SINGLE = [("low", 0, 45), ("high", 45, 135), ("recovery", 135, 240)]


def phase_of(t, segments):
    for name, low, high in segments:
        if low <= t < high:
            return name
    return "drain"


def core_seconds(rep, base_epoch):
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
    return round(total, 1)


def analyse(tag, trace_name, segments, records):
    arrivals = json.loads((BASE / "runs" / f"{tag}_arrivals.json").read_text())
    ids = [int(t["task_id"]) for t in arrivals["tasks"] if t.get("task_id")]
    offsets = {int(t["task_id"]): t["scheduled_offset"] for t in arrivals["tasks"] if t.get("task_id")}
    subset = records[records.task_id.isin(ids)].copy()
    subset["t"] = subset.task_id.map(offsets)
    subset["phase"] = subset.t.map(lambda value: phase_of(value, segments))
    waits = (subset.started_at - subset.created_at).dt.total_seconds()
    e2e = (subset.finished_at - subset.created_at).dt.total_seconds()
    rep = pd.read_csv(BASE / "runs" / f"{tag}_replicas.csv")
    core = core_seconds(rep, arrivals["base_epoch"])
    third = waits[subset.phase == "high2"] if "high2" in set(subset.phase) else waits.iloc[0:0]
    dec_path = BASE / "runs" / f"{tag}_decisions.csv"
    decisions = pd.read_csv(dec_path) if dec_path.is_file() else pd.DataFrame()
    asr_dec = decisions[decisions.pool == "asr"] if not decisions.empty else pd.DataFrame()
    scale_events = int((asr_dec.applied == "yes").sum()) if not asr_dec.empty else 0
    down_resets = int(asr_dec.down_reset_reason.fillna("").ne("").sum()) if "down_reset_reason" in asr_dec else 0
    m2_bypass = int(asr_dec.m2_bypass.fillna(False).astype(bool).sum()) if "m2_bypass" in asr_dec else 0
    return {
        "tag": tag, "trace": trace_name, "tasks": int(len(subset)), "missing": int(len(ids) - len(subset)),
        "p95_wait": round(float(waits.quantile(0.95)), 3),
        "p95_e2e": round(float(e2e.quantile(0.95)), 3),
        "max_wait": round(float(waits.max()), 3),
        "slo_violations": int((waits > SLO).sum()),
        "slo_violation_rate": round(float((waits > SLO).mean()), 4),
        "high2_p95": None if third.empty else round(float(third.quantile(0.95)), 3),
        "high2_violations": None if third.empty else int((third > SLO).sum()),
        "allocated_core_seconds": core,
        "max_replicas": int(rep.replicas.max()),
        "replica_changes": int((rep.replicas.diff().fillna(0) != 0).sum()),
        "scale_events": scale_events, "down_timer_resets": down_resets, "m2_bypasses": m2_bypass,
        "failures": int((subset.status != "succeeded").sum()),
        "max_attempts": int(subset.attempts.max()),
        "retries": int((subset.attempts > 1).sum()),
        "duplicates": int(subset.task_id.duplicated().sum()),
    }


def main():
    records = pd.concat([pd.read_csv(D3 / "task_records.csv"), pd.read_csv(BASE / "task_records.csv")],
                        ignore_index=True).drop_duplicates("task_id")
    for column in ("created_at", "started_at", "finished_at"):
        records[column] = pd.to_datetime(records[column], utc=True)
    windows = pd.read_csv(BASE / "run_windows.csv")
    rows = []
    for run in windows.itertuples(index=False):
        segments = SINGLE if run.tag == "D_single" else TWO_BURST
        rows.append(analyse(run.tag, "dynamic_240s" if run.tag == "D_single" else "two_bursts_240s",
                            segments, records))
    frame = pd.DataFrame(rows)
    frame.to_csv(BASE / "ablation_results.csv", index=False)
    print(frame.to_string(index=False))


if __name__ == "__main__":
    main()
