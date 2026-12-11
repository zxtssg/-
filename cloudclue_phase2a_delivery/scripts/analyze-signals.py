"""Small descriptive breakdowns; no prediction model is trained here."""
import collections
import csv
import json
import statistics
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def rows(name):
    with (root / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def summary(values):
    values = sorted(float(value) for value in values)
    if not values: return {"n": 0, "mean": None, "p95": None}
    at = (len(values)-1) * .95
    lo = int(at)
    return {"n": len(values), "mean": statistics.mean(values),
            "p95": values[lo] + (values[min(lo+1, len(values)-1)] - values[lo]) * (at-lo)}


manifest = json.loads((root / "experiment_manifest.json").read_text(encoding="utf-8"))
scenario = {run["experiment_id"]: run["scenario"] for run in manifest["runs"]}
tasks, series, labels = rows("task_records.csv"), rows("workload_timeseries.csv"), rows("workload_labels.csv")
output = {"by_scenario": {}, "asr_cpu_by_audio_duration": {}, "stft_cpu_by_method": {}}
for name in sorted(set(scenario.values())):
    this_tasks = [row for row in tasks if scenario[row["experiment_id"]] == name]
    this_series = [row for row in series if scenario[row["experiment_id"]] == name]
    this_labels = [row for row in labels if scenario[row["experiment_id"]] == name]
    output["by_scenario"][name] = {
        "api_requests_10s": summary(row["api_requests_10s"] for row in this_series),
        "future_api_30s": summary(row["api_requests_future_30s"] for row in this_labels),
        "future_stft_30s": summary(row["stft_arrivals_future_30s"] for row in this_labels),
        "future_asr_30s": summary(row["asr_arrivals_future_30s"] for row in this_labels),
        "asr_wait_seconds": summary(row["queue_wait_seconds"] for row in this_tasks if row["task_type"] == "asr"),
        "stft_wait_seconds": summary(row["queue_wait_seconds"] for row in this_tasks if row["task_type"] == "stft"),
        "max_pending_tasks": max(float(row["stft_pending"])+float(row["asr_pending"]) for row in this_series),
    }
asr = [row for row in tasks if row["task_type"] == "asr"]
for label, lower, upper in (("under_10s", 0, 10), ("10_to_25s", 10, 25),
                            ("25_to_45s", 25, 45), ("45s_plus", 45, float("inf"))):
    output["asr_cpu_by_audio_duration"][label] = summary(row["cpu_time_seconds"] for row in asr
        if lower <= float(row["audio_duration_seconds"]) < upper)
for method in sorted(set(row["analysis_method"] for row in tasks if row["task_type"] == "stft")):
    output["stft_cpu_by_method"][method] = summary(row["cpu_time_seconds"] for row in tasks
        if row["task_type"] == "stft" and row["analysis_method"] == method)
(root / "signal_summary.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(output, ensure_ascii=False))
