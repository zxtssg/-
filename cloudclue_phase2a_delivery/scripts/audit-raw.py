"""Summarize unchanged real HTTP and Prometheus raw records for the delivery."""
import collections
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
raw = root / "logs" / "raw"
manifest = json.loads((raw / "experiment_manifest.json").read_text(encoding="utf-8"))


def read(name):
    return [json.loads(line) for line in (raw / name).read_text(encoding="utf-8").splitlines() if line]


rows = []
for run in manifest["runs"]:
    name = run["experiment_id"]
    snapshots = read(f"{name}-snapshots.jsonl")
    events = read(f"{name}-api-events.jsonl")
    prom = read(f"{name}-prom-raw.jsonl")
    rooms = read(f"{name}-rooms.jsonl")
    up = collections.Counter()
    for entry in prom:
        for sample in entry["vector"]:
            metric = sample["metric"]
            if metric.get("__name__") == "up" and sample["value"][1] == "1":
                up[metric.get("job")] += 1
    rows.append({
        "experiment_id": name, "scenario": run["scenario"], "rooms": len(rooms),
        "snapshots": len(snapshots), "api_events": len(events),
        "api_error_events": sum(event["status"] is None or event["status"] >= 400 for event in events),
        "stft_submissions": sum(event["route"] == "stft_arrival" and event["status"] == 200 for event in events),
        "asr_submissions": sum(event["route"] == "asr_arrival" and event["status"] == 200 for event in events),
        "prometheus_up_samples_by_job": dict(up),
        "min_memavailable_kib": min(row["host_memavailable_kib"] for row in snapshots),
        "max_swap_used_kib": max(row["host_swap_used_kib"] for row in snapshots),
        "max_host_cpu_psi_some_avg10": max(row["host_cpu_psi_some_avg10"] or 0 for row in snapshots),
        "max_pod_cpu_cores": max(row["pod_cpu_usage_cores"] for row in snapshots),
        "max_pod_memory_bytes": max(row["pod_memory_usage_bytes"] for row in snapshots),
        "active_players_min": min(row["active_players"] for row in snapshots),
        "active_players_max": max(row["active_players"] for row in snapshots),
        "max_total_pending": max(row["stft_pending"] + row["asr_pending"] for row in snapshots),
        "protected_service_http_all_200": all(row["protected_service_http"] == 200 for row in snapshots),
    })
summary = {"runs": rows, "total_snapshots": sum(row["snapshots"] for row in rows),
           "total_stft_submissions": sum(row["stft_submissions"] for row in rows),
           "total_asr_submissions": sum(row["asr_submissions"] for row in rows),
           "total_api_error_events": sum(row["api_error_events"] for row in rows),
           "min_memavailable_kib": min(row["min_memavailable_kib"] for row in rows)}
(root / "raw_audit.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({key: value for key, value in summary.items() if key != "runs"}))
