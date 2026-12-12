"""Merge the real ASR arm records and the real STFT records into one TARA dataset."""
import argparse
import json
from pathlib import Path

import pandas as pd

STFT_COLUMNS = [
    "task_id", "session_id", "source_id", "audio_id", "task_type", "arm", "success",
    "created_at", "started_at", "finished_at", "queue_wait_seconds",
    "cpu_time_seconds", "execution_seconds", "task_container_memory_peak_bytes",
    "memory_attribution", "audio_duration_seconds", "input_bytes", "sample_rate_hz",
    "input_channels", "worker_cpu_limit_millicores", "worker_memory_limit_mib",
    "worker_threads", "worker_replica_count", "cold_start", "n_fft", "hop_length",
    "analysis_method", "analysis_start_seconds", "analysis_end_seconds",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--asr-csv", required=True)
    parser.add_argument("--stft-jsonl", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    asr = pd.read_csv(args.asr_csv)
    rows = []
    for line in Path(args.stft_jsonl).read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        record = json.loads(line)
        record["arm"] = "S"
        record["worker_replica_count"] = record.get("worker_replica_count") or 1
        rows.append({column: record.get(column) for column in STFT_COLUMNS})
    stft = pd.DataFrame(rows, columns=STFT_COLUMNS)
    for column in asr.columns:
        if column not in stft.columns:
            stft[column] = None
    combined = pd.concat([asr, stft], ignore_index=True, sort=False)
    combined = combined[combined["success"].astype(bool)]
    if combined["task_id"].duplicated().any():
        raise ValueError("duplicate task ids across ASR and STFT records")
    combined.to_csv(out / "task_records.csv", index=False)
    summary = {
        "rows": int(len(combined)),
        "by_type": combined.groupby("task_type").size().to_dict(),
        "independent_sources": combined.groupby("task_type")["source_id"].nunique().to_dict(),
        "stft_parameter_combinations": int(combined[combined.task_type == "stft"][
            ["n_fft", "hop_length", "analysis_method"]].drop_duplicates().shape[0]),
        "stft_n_fft_values": sorted(int(v) for v in combined[combined.task_type == "stft"].n_fft.dropna().unique()),
        "asr_cpu_limits": sorted(int(v) for v in combined[combined.task_type == "asr"].worker_cpu_limit_millicores.dropna().unique()),
    }
    (out / "tara_dataset_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
