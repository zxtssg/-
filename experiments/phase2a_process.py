"""Clean real Phase2A logs and construct strictly future 30/60s labels."""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from datetime import datetime
from pathlib import Path


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def corr(xs, ys):
    pairs = [(float(x), float(y)) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3: return None
    x, y = zip(*pairs)
    if len(set(x)) < 2 or len(set(y)) < 2: return None
    return statistics.correlation(x, y)


def describe(values):
    cleaned = sorted(float(value) for value in values if value is not None)
    if not cleaned: return {"count": 0, "min": None, "mean": None, "median": None, "p95": None, "max": None}
    upper = (len(cleaned) - 1) * .95
    lo = math.floor(upper)
    p95 = cleaned[lo] + (cleaned[min(lo + 1, len(cleaned) - 1)] - cleaned[lo]) * (upper - lo)
    return {"count": len(cleaned), "min": cleaned[0], "mean": statistics.mean(cleaned),
            "median": statistics.median(cleaned), "p95": p95, "max": cleaned[-1]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", required=True)
    parser.add_argument("--task-jsonl", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    raw, out = Path(args.raw_dir), Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((raw / "experiment_manifest.json").read_text(encoding="utf-8"))
    runs = manifest["runs"]
    session_to_run = {}
    events_by_run = {}
    prom_vectors_by_run = {}
    snapshots = []
    for run in runs:
        name = run["experiment_id"]
        for room in read_jsonl(raw / f"{name}-rooms.jsonl"):
            assert room["session_id"] not in session_to_run
            session_to_run[room["session_id"]] = name
        events_by_run[name] = read_jsonl(raw / f"{name}-api-events.jsonl")
        prom_vectors_by_run[name] = read_jsonl(raw / f"{name}-prom-raw.jsonl")
        run_snapshots = read_jsonl(raw / f"{name}-snapshots.jsonl")
        assert len({row["timestamp"] for row in run_snapshots}) == len(run_snapshots)
        snapshots += run_snapshots
    assert len({(row["experiment_id"], row["sample_index"]) for row in snapshots}) == len(snapshots)
    snap_fields = list(snapshots[0]) if snapshots else ["timestamp", "experiment_id"]
    write_csv(out / "workload_timeseries.csv", snapshots, snap_fields)

    labels = []
    for run in runs:
        name = run["experiment_id"]
        by_run = [row for row in snapshots if row["experiment_id"] == name]
        for row in by_run:
            t = datetime.fromisoformat(row["timestamp"]).timestamp()
            # The run ends after its final sample, which can precede the planned
            # duration. Only label horizons fully observed before the real end.
            if t + 60 > datetime.fromisoformat(run["finished_at"]).timestamp():
                continue
            def future(route, horizon):
                return sum(t < event["epoch"] <= t + horizon and event["status"] is not None and
                           (route is None or (event["route"] == route and 200 <= event["status"] < 300))
                           for event in events_by_run[name])
            labels.append({"timestamp": row["timestamp"], "experiment_id": name,
                "api_requests_future_30s": future(None, 30), "api_requests_future_60s": future(None, 60),
                "stft_arrivals_future_30s": future("stft_arrival", 30),
                "stft_arrivals_future_60s": future("stft_arrival", 60),
                "asr_arrivals_future_30s": future("asr_arrival", 30),
                "asr_arrivals_future_60s": future("asr_arrival", 60)})
    label_fields = ["timestamp", "experiment_id", "api_requests_future_30s", "api_requests_future_60s",
                    "stft_arrivals_future_30s", "stft_arrivals_future_60s",
                    "asr_arrivals_future_30s", "asr_arrivals_future_60s"]
    write_csv(out / "workload_labels.csv", labels, label_fields)

    tasks = [item for item in read_jsonl(Path(args.task_jsonl)) if item["session_id"] in session_to_run]
    for item in tasks:
        item["experiment_id"] = session_to_run[item["session_id"]]
        item["corpus_source"] = "Phase1A WAV" if item["task_type"] == "asr" else "original game L1"
    assert len({item["task_id"] for item in tasks}) == len(tasks)
    task_fields = list(tasks[0]) if tasks else ["task_id", "session_id", "experiment_id"]
    write_csv(out / "task_records.csv", tasks, task_fields)
    summary = []
    for run in runs:
        name = run["experiment_id"]
        subset = [task for task in tasks if task["experiment_id"] == name]
        series = [row for row in snapshots if row["experiment_id"] == name]
        summary.append({"experiment_id": name, "scenario": run["scenario"],
            "duration_seconds": run["planned_duration_seconds"], "rooms": run["rooms_created"],
            "snapshots": len(series), "stft_tasks": sum(task["task_type"] == "stft" for task in subset),
            "asr_tasks": sum(task["task_type"] == "asr" for task in subset),
            "task_failures": sum(not task["success"] for task in subset),
            "max_active_players": max((row["active_players"] for row in series), default=None),
            "max_queue": max((row["stft_pending"] + row["asr_pending"] for row in series), default=None),
            "min_memavailable_kib": min((row["host_memavailable_kib"] for row in series), default=None)})
    write_csv(out / "workload_scenario_summary.csv", summary, list(summary[0]) if summary else ["experiment_id"])
    valid = [task for task in tasks if task["success"] and task["cpu_time_seconds"] is not None]
    stft = [task for task in valid if task["task_type"] == "stft"]
    asr = [task for task in valid if task["task_type"] == "asr"]
    linked = {(row["experiment_id"], row["timestamp"]): row for row in snapshots}
    required = ("task_id", "session_id", "task_type", "created_at", "started_at", "finished_at",
                "queue_wait_seconds", "execution_seconds", "cpu_time_seconds", "input_bytes",
                "worker_cpu_limit_millicores", "worker_memory_limit_mib", "worker_threads",
                "worker_replica_count", "success")
    missing_by_field = {field: sum(item.get(field) is None or item.get(field) == "" for item in tasks)
                        for field in required}
    series_required = ("timestamp", "experiment_id", "active_rooms", "active_players",
                       "api_requests_10s", "stft_arrivals_10s", "asr_arrivals_10s",
                       "stft_pending", "asr_pending", "pod_cpu_usage_cores", "pod_memory_usage_bytes",
                       "api_replicas", "stft_replicas", "asr_replicas", "host_memavailable_kib",
                       "protected_service_http")
    series_missing_by_field = {field: sum(row.get(field) is None or row.get(field) == "" for row in snapshots)
                               for field in series_required}
    intervals = []
    for run in runs:
        times = sorted(datetime.fromisoformat(row["timestamp"]).timestamp() for row in snapshots
                       if row["experiment_id"] == run["experiment_id"])
        intervals.extend(b - a for a, b in zip(times, times[1:]))
    queue_delta_mismatch = sum(
        item["created_at"] and item["started_at"] and item["queue_wait_seconds"] is not None and
        abs(item["queue_wait_seconds"] -
            (datetime.fromisoformat(item["started_at"]) - datetime.fromisoformat(item["created_at"])).total_seconds()) > .05
        for item in tasks)
    execution_timestamp_mismatch = sum(
        item["started_at"] and item["finished_at"] and item["execution_seconds"] is not None and
        abs(item["execution_seconds"] -
            (datetime.fromisoformat(item["finished_at"]) - datetime.fromisoformat(item["started_at"])).total_seconds()) > 1.0
        for item in tasks)
    unmatched_submit_events = 0
    for run in runs:
        name = run["experiment_id"]
        for kind, route in (("stft", "stft_arrival"), ("asr", "asr_arrival")):
            event_times = sorted(event["epoch"] for event in events_by_run[name]
                                 if event["route"] == route and event["status"] == 200)
            task_times = sorted(datetime.fromisoformat(item["created_at"]).timestamp() for item in tasks
                                if item["experiment_id"] == name and item["task_type"] == kind)
            unmatched_submit_events += sum(not any(abs(event_at - task_at) <= 5 for task_at in task_times)
                                           for event_at in event_times)
    cohort_field_names = set(snap_fields)
    forbidden_future_inputs = {"planned_offsets", "next_action_at", "future_task_count",
                               "api_requests_future_30s", "api_requests_future_60s",
                               "stft_arrivals_future_30s", "stft_arrivals_future_60s",
                               "asr_arrivals_future_30s", "asr_arrivals_future_60s"}
    arrival_mismatch = sum(any(
        sum(task["task_type"] == kind and task["experiment_id"] == run["experiment_id"] for task in tasks) !=
        sum(event["route"] == route and event["status"] == 200 for event in events_by_run[run["experiment_id"]])
        for kind, route in (("stft", "stft_arrival"), ("asr", "asr_arrival"))) for run in runs)
    quality = {"runs": len(runs), "snapshots": len(snapshots), "label_rows_uncensored": len(labels),
        "task_rows": len(tasks), "valid_stft": len(stft), "valid_asr": len(asr),
        "task_missing_cpu_time": sum(item["cpu_time_seconds"] is None for item in tasks),
        "task_missing_worker_limit": sum(item["worker_cpu_limit_millicores"] is None for item in tasks),
        "duplicate_task_ids": len(tasks) - len({item["task_id"] for item in tasks}),
        "task_arrival_mismatch_runs": arrival_mismatch,
        "run_failures": sum(len(run.get("failures", [])) for run in runs),
        "task_required_missing_by_field": missing_by_field,
        "timeseries_required_missing_by_field": series_missing_by_field,
        "task_queue_wait_timestamp_mismatch": queue_delta_mismatch,
        "task_execution_timestamp_mismatch_over_1s": execution_timestamp_mismatch,
        "submit_events_without_task_within_5s": unmatched_submit_events,
        "task_nonpositive_execution": sum(item["execution_seconds"] is not None and item["execution_seconds"] <= 0 for item in tasks),
        "task_nonpositive_cpu_time": sum(item["cpu_time_seconds"] is not None and item["cpu_time_seconds"] <= 0 for item in tasks),
        "task_cpu_attribution_methods": sorted(set(item.get("cpu_attribution") for item in tasks if item.get("cpu_attribution"))),
        "snapshot_interval_seconds_min": min(intervals) if intervals else None,
        "snapshot_interval_seconds_median": statistics.median(intervals) if intervals else None,
        "snapshot_interval_seconds_max": max(intervals) if intervals else None,
        "snapshot_intervals_outside_8_to_12_seconds": sum(not 8 <= gap <= 12 for gap in intervals),
        "timeseries_future_feature_leak_columns": sorted(cohort_field_names & forbidden_future_inputs),
        "runs_with_player_variation": sum(len({row["active_players"] for row in snapshots if row["experiment_id"] == run["experiment_id"]}) > 1 for run in runs),
        "runs_with_stage_variation": sum(len({tuple(row.get(f"stage_{stage}", 0) for stage in ("created", "joined", "evidence", "analysis", "conclusion", "revealed")) for row in snapshots if row["experiment_id"] == run["experiment_id"]}) > 1 for run in runs),
        "descriptive": {
            "api_requests_10s": describe(row.get("api_requests_10s") for row in snapshots),
            "active_players": describe(row.get("active_players") for row in snapshots),
            "stft_cpu_time_seconds": describe(item["cpu_time_seconds"] for item in stft),
            "stft_execution_seconds": describe(item["execution_seconds"] for item in stft),
            "stft_queue_wait_seconds": describe(item["queue_wait_seconds"] for item in stft),
            "asr_cpu_time_seconds": describe(item["cpu_time_seconds"] for item in asr),
            "asr_execution_seconds": describe(item["execution_seconds"] for item in asr),
            "asr_queue_wait_seconds": describe(item["queue_wait_seconds"] for item in asr),
            "host_memavailable_kib": describe(row.get("host_memavailable_kib") for row in snapshots),
            "host_swap_used_kib": describe(row.get("host_swap_used_kib") for row in snapshots),
            "host_cpu_psi_some_avg10": describe(row.get("host_cpu_psi_some_avg10") for row in snapshots),
            "pod_cpu_usage_cores": describe(row.get("pod_cpu_usage_cores") for row in snapshots),
            "pod_memory_usage_bytes": describe(row.get("pod_memory_usage_bytes") for row in snapshots),
        },
        "bad_task_timestamp_order": sum(any(item[a] and item[b] and datetime.fromisoformat(item[a]) > datetime.fromisoformat(item[b])
            for a, b in (("created_at", "started_at"), ("started_at", "finished_at"))) for item in tasks),
        "prometheus_api_down_snapshots": sum(not row["prometheus_api_up"] for row in snapshots),
        "prometheus_kube_down_snapshots": sum(not row["prometheus_kube_up"] for row in snapshots),
        "prometheus_stft_down_snapshots": sum(not any(sample["metric"].get("__name__") == "up" and
            sample["metric"].get("job") == "cloudclue-stft-worker" and sample["value"][1] == "1"
            for sample in entry["vector"]) for entries in prom_vectors_by_run.values() for entry in entries),
        "prometheus_asr_down_snapshots": sum(not any(sample["metric"].get("__name__") == "up" and
            sample["metric"].get("job") == "cloudclue-asr-worker" and sample["value"][1] == "1"
            for sample in entry["vector"]) for entries in prom_vectors_by_run.values() for entry in entries),
        "correlations_exploratory": {
            "active_players_vs_future_api_30s": corr([linked[(l["experiment_id"],l["timestamp"])]["active_players"] for l in labels],
                [l["api_requests_future_30s"] for l in labels]),
            "evidence_stage_rooms_vs_future_stft_30s": corr([linked[(l["experiment_id"],l["timestamp"])]["stage_evidence"] for l in labels],
                [l["stft_arrivals_future_30s"] for l in labels]),
            "asr_audio_duration_vs_cpu_time": corr([t["audio_duration_seconds"] for t in asr], [t["cpu_time_seconds"] for t in asr]),
            "stft_interval_vs_cpu_time": corr([t["analysis_end_seconds"]-t["analysis_start_seconds"] for t in stft], [t["cpu_time_seconds"] for t in stft]),
        }}
    (out / "quality_summary.json").write_text(json.dumps(quality, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(quality, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
