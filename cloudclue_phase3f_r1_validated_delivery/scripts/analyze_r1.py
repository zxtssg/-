"""Phase 3F-R1 analysis: valid M1/M2 ablation vs the original four-run baseline."""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "experiments/phase3f_r1"
D3 = ROOT / "experiments/phase3d"
SLO = 20.0
WINDOW = 240.0
TWO = [("high1", 0, 60), ("low1", 60, 125), ("high2", 125, 185), ("low2", 185, 240)]
SINGLE = [("low", 0, 45), ("high", 45, 135), ("recovery", 135, 240)]
BASELINE = [  # Phase 3F original-policy runs (same 96-task trace)
    {"tag": "A_f3f_C", "p95_wait": 17.253, "slo_violations": 0, "allocated_core_seconds": 402.4},
    {"tag": "A_f3f_A", "p95_wait": 16.013, "slo_violations": 0, "allocated_core_seconds": 368.0},
    {"tag": "A_f3f_D", "p95_wait": 17.188, "slo_violations": 0, "allocated_core_seconds": 404.2},
    {"tag": "A_f3f_B", "p95_wait": 16.260, "slo_violations": 0, "allocated_core_seconds": 371.0},
]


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
    dec = pd.read_csv(BASE / "runs" / f"{tag}_decisions.csv")
    asr = dec[dec.pool == "asr"].copy()
    scale = asr[asr.applied == "yes"]
    m1_resets = asr[asr.down_reset_reason.fillna("").ne("")].copy()
    bypass_rows = asr[asr.m2_state == "bypassed"] if "m2_state" in asr else asr.iloc[0:0]
    blocked = asr[asr.reason.fillna("").str.contains("cooldown")]
    high2 = waits[subset.phase == "high2"] if "high2" in set(subset.phase) else waits.iloc[0:0]
    return {
        "tag": tag, "trace": trace_name, "tasks": int(len(subset)), "missing": int(len(ids) - len(subset)),
        "p95_wait": round(float(waits.quantile(0.95)), 3),
        "p95_e2e": round(float(e2e.quantile(0.95)), 3),
        "max_wait": round(float(waits.max()), 3),
        "slo_violations": int((waits > SLO).sum()),
        "slo_violation_rate": round(float((waits > SLO).mean()), 4),
        "high2_p95": None if high2.empty else round(float(high2.quantile(0.95)), 3),
        "high2_violations": None if high2.empty else int((high2 > SLO).sum()),
        "allocated_core_seconds": core,
        "max_replicas": int(rep.replicas.max()),
        "replica_changes": int((rep.replicas.diff().fillna(0) != 0).sum()),
        "scale_events": int(len(scale)),
        "down_timer_resets": int(len(m1_resets)),
        "m1_reset_reasons": "|".join(sorted(set(m1_resets.down_reset_reason.dropna()))),
        "m2_bypasses": int(len(bypass_rows)),
        "cooldown_blocks": int(len(blocked)),
        "first_scale_after_high": _first_scale(asr, arrivals["base_epoch"], 0 if trace_name == "dynamic_240s" else 125),
        "failures": int((subset.status != "succeeded").sum()),
        "max_attempts": int(subset.attempts.max()),
        "retries": int((subset.attempts > 1).sum()),
        "duplicates": int(subset.task_id.duplicated().sum()),
    }


def _first_scale(asr, base_epoch, segment_start):
    scale = asr[(asr.applied == "yes") & (asr.desired_replicas > asr.current_replicas)]
    if scale.empty:
        return None
    moment = pd.to_datetime(scale.timestamp, utc=True).astype("int64").iloc[0] / 1e9
    return round(float(moment) - base_epoch - segment_start, 1)


def main():
    records = pd.concat([pd.read_csv(D3 / "task_records.csv"), pd.read_csv(BASE / "task_records.csv")],
                        ignore_index=True).drop_duplicates("task_id")
    for column in ("created_at", "started_at", "finished_at"):
        records[column] = pd.to_datetime(records[column], utc=True)
    windows = pd.read_csv(BASE / "run_windows.csv")
    rows, events = [], []
    for run in windows.itertuples(index=False):
        segments = SINGLE if run.tag == "D_single" else TWO
        rows.append(analyse(run.tag, "dynamic_240s" if run.tag == "D_single" else "two_bursts_240s",
                            segments, records))
        dec = pd.read_csv(BASE / "runs" / f"{run.tag}_decisions.csv")
        for row in dec[(dec.pool == "asr")].itertuples(index=False):
            if row.applied == "yes" or getattr(row, "m2_state", "none") == "bypassed" or row.down_reset_reason:
                events.append({"run": run.tag, "timestamp": row.timestamp, "reason": row.reason,
                               "applied": row.applied, "current": row.current_replicas,
                               "desired": row.desired_replicas, "pending": row.pending,
                               "m1_reset": row.down_reset_reason, "m2_state": getattr(row, "m2_state", ""),
                               "down_elapsed": getattr(row, "down_elapsed_seconds", "")})
    frame = pd.DataFrame(rows)
    base = pd.DataFrame(BASELINE)
    frame.to_csv(BASE / "ablation_results.csv", index=False)
    base.to_csv(BASE / "baseline_runs.csv", index=False)
    pd.DataFrame(events).to_csv(BASE / "mechanism_events.csv", index=False)
    print(frame.to_string(index=False))
    print("\nbaseline A (original policy, 4 runs):", base.p95_wait.mean().round(3),
          "P95 mean, range", (base.p95_wait.min(), base.p95_wait.max()),
          "| core mean", base.allocated_core_seconds.mean().round(1))


if __name__ == "__main__":
    main()
