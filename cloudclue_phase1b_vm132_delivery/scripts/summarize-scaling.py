"""Consolidate the six vm-132 worker-scaling runs from their raw JSON/CSV."""
import csv
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "logs" / "scaling-results"
OUT = ROOT / "worker_scaling_benchmark.csv"

rows = []
for workers in (1, 2):
    for run in (1, 2, 3):
        stem = f"scaling-w{workers}-r{run}"
        summary = json.loads((RAW / f"{stem}.json").read_text(encoding="utf-8"))
        with (RAW / f"{stem}.csv").open(newline="", encoding="utf-8") as stream:
            tasks = list(csv.DictReader(stream))
        assert len(tasks) == 20 and summary["submitted"] == 20
        assert all(row["status"] == "succeeded" for row in tasks)
        assert len({row["task_id"] for row in tasks}) == 20
        assert summary["completed"] == 20 and summary["failed"] == 0
        assert summary["total_cpu_budget_millicores"] == 1000
        rows.append({
            "workers": workers,
            "run_id": run,
            "worker_cpu_limit_millicores": 1000 // workers,
            "worker_memory_limit_mib": 512,
            "total_cpu_budget_millicores": 1000,
            "total_worker_memory_limit_mib": 512 * workers,
            "submitted": summary["submitted"],
            "completed": summary["completed"],
            "failed": summary["failed"],
            "total_completion_seconds": summary["total_completion_seconds"],
            "throughput_tasks_per_second": summary["throughput_tasks_per_second"],
            "mean_queue_wait_seconds": summary["mean_queue_wait_seconds"],
            "p95_queue_wait_seconds": summary["p95_queue_wait_seconds"],
            "audio_id": summary["audio_id"],
            "audio_duration_seconds": summary["audio_duration_seconds"],
            "dataset_note": summary["dataset_note"],
            "source_json": f"logs/scaling-results/{stem}.json",
            "source_csv": f"logs/scaling-results/{stem}.csv",
        })

with OUT.open("w", newline="", encoding="utf-8") as stream:
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)

for workers in (1, 2):
    group = [row for row in rows if row["workers"] == workers]
    print(json.dumps({"workers": workers, "runs": len(group), "tasks": sum(row["submitted"] for row in group),
        "throughput_mean": statistics.mean(row["throughput_tasks_per_second"] for row in group),
        "completion_mean_seconds": statistics.mean(row["total_completion_seconds"] for row in group),
        "queue_mean_seconds": statistics.mean(row["mean_queue_wait_seconds"] for row in group),
        "queue_p95_mean_seconds": statistics.mean(row["p95_queue_wait_seconds"] for row in group)}))
