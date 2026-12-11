"""Phase 3C capacity analysis and curves."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "experiments/phase3c"
SLO = 20.0


def run_metrics(window, tasks):
    start = pd.Timestamp(window.submit_start)
    submit_end = pd.Timestamp(window.submit_end)
    drain_end = pd.Timestamp(window.drain_end)
    created = pd.to_datetime(tasks.created_at, utc=True)
    subset = tasks[(created >= start) & (created <= drain_end)]
    waits = (pd.to_datetime(subset.started_at, utc=True) - pd.to_datetime(subset.created_at, utc=True)).dt.total_seconds()
    e2e = (pd.to_datetime(subset.finished_at, utc=True) - pd.to_datetime(subset.created_at, utc=True)).dt.total_seconds()
    submit_phase = sum(1 for t in subset.itertuples(index=False) if pd.Timestamp(t.created_at) <= submit_end)
    window_seconds = max(1.0, (drain_end - start).total_seconds())
    return {
        "run_id": window.run_id, "replicas": window.replicas, "rate": window.rate,
        "submitted": int(window.submitted),
        "observed_arrival_rate": round(int(window.submitted) / 90.0, 4),
        "submit_phase_seconds": 90.0,
        "drain_phase_seconds": round((drain_end - submit_end).total_seconds(), 1),
        "total_window_seconds": round(window_seconds, 1),
        "throughput_tasks_per_second": round(len(subset) / window_seconds, 4),
        "queue_max_pending": None,
        "queue_mean_pending": None,
        "p50_wait": round(float(waits.quantile(0.50)), 3) if len(waits) else None,
        "p95_wait": round(float(waits.quantile(0.95)), 3) if len(waits) else None,
        "max_wait": round(float(waits.max()), 3) if len(waits) else None,
        "p95_e2e": round(float(e2e.quantile(0.95)), 3) if len(e2e) else None,
        "slo_violations": int((waits > SLO).sum()),
        "slo_violation_rate": round(float((waits > SLO).mean()), 4) if len(waits) else None,
        "mean_exec_seconds": round(float(subset.execution_seconds.mean()), 3) if len(subset) else None,
        "total_exec_seconds": round(float(subset.execution_seconds.sum()), 1),
        "retries": int((subset.attempts > 1).sum()) if len(subset) else 0,
        "failures": int((subset.status != "succeeded").sum()) if len(subset) else 0,
        "tasks": int(len(subset)),
        "submit_phase_tasks": submit_phase,
    }


def main():
    windows = pd.read_csv(OUT / "run_windows.csv")
    tasks = pd.read_csv(OUT / "task_records.csv")
    rows = []
    for window in windows.itertuples(index=False):
        row = run_metrics(window, tasks)
        queue_path = OUT / "runs" / f"rep{window.replicas}_rate{window.rate}_queue.csv"
        if queue_path.is_file():
            queue = pd.read_csv(queue_path)
            row["queue_max_pending"] = int(queue.asr_pending.max())
            row["queue_mean_pending"] = round(float(queue.asr_pending.mean()), 2)
            row["queue_max_running"] = int(queue.asr_running.max())
            row["monitor_samples"] = int(len(queue))
        arrivals_path = OUT / "runs" / f"rep{window.replicas}_rate{window.rate}_arrivals.json"
        if arrivals_path.is_file():
            arrivals = json.loads(arrivals_path.read_text())
            row["submit_errors"] = int(sum(1 for item in arrivals["tasks"] if item.get("error")))
            offsets = [item["offset_actual"] for item in arrivals["tasks"] if item.get("task_id")]
            row["actual_submit_span_seconds"] = round(max(offsets) - min(offsets), 2) if offsets else None
        rows.append(row)
    frame = pd.DataFrame(rows).sort_values(["replicas", "rate"])
    frame["allocated_core_seconds"] = (frame.replicas * frame.total_window_seconds).round(1)
    frame.to_csv(OUT / "capacity_results.csv", index=False)
    print(frame.to_string(index=False))

    # curves
    curves = OUT / "capacity_curves"
    curves.mkdir(exist_ok=True)
    for metric, ylabel, name in (("p95_wait", "P95 queue wait (s)", "rate_vs_p95_wait"),
                                 ("throughput_tasks_per_second", "Throughput (tasks/s)", "rate_vs_throughput"),
                                 ("slo_violation_rate", "SLO violation rate", "rate_vs_slo_violation"),
                                 ("queue_max_pending", "Max pending", "rate_vs_queue_depth")):
        fig, ax = plt.subplots(figsize=(6, 4))
        for replicas, group in frame.groupby("replicas"):
            ax.plot(group.rate, group[metric], marker="o", label=f"{replicas} worker(s)")
        ax.set_xlabel("Offered arrival rate (tasks/s)")
        ax.set_ylabel(ylabel)
        ax.legend()
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(curves / f"{name}.png", dpi=120)
        plt.close(fig)

    # queue timeline
    fig, ax = plt.subplots(figsize=(8, 4))
    for window in windows.itertuples(index=False):
        path = OUT / "runs" / f"rep{window.replicas}_rate{window.rate}_queue.csv"
        if not path.is_file():
            continue
        queue = pd.read_csv(path)
        ax.plot(range(len(queue)), queue.asr_pending, label=f"{window.replicas}x {window.rate}/s")
    ax.set_xlabel("5 s sample")
    ax.set_ylabel("pending ASR tasks")
    ax.legend(fontsize=7)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(curves / "queue_timeline.png", dpi=120)
    plt.close(fig)
    print("curves written to", curves)


if __name__ == "__main__":
    main()

