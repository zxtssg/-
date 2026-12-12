"""Use disposable synthetic timestamps to check future-window boundaries only."""
import csv
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

processor = Path(__file__).resolve().parents[2] / "experiments" / "phase2a_process.py"
start = datetime(2026, 1, 1, tzinfo=timezone.utc)
with tempfile.TemporaryDirectory(prefix="phase2a-label-check-") as temporary:
    root = Path(temporary)
    raw, out = root / "raw", root / "out"
    raw.mkdir()
    name = "label-boundary-test"
    run = {"experiment_id": name, "scenario": "synthetic_unit_check", "started_at": start.isoformat(),
           "finished_at": (start + timedelta(seconds=100)).isoformat(),
           "planned_duration_seconds": 100, "rooms_created": 0, "snapshot_count": 10}
    (raw / "experiment_manifest.json").write_text(json.dumps({"runs": [run]}))
    (raw / f"{name}-rooms.jsonl").write_text("")
    (raw / f"{name}-snapshots.jsonl").write_text("".join(json.dumps({
        "timestamp": (start + timedelta(seconds=10*i)).isoformat(), "experiment_id": name,
        "sample_index": i, "active_players": 1, "stage_evidence": 1,
        "stft_pending": 0, "asr_pending": 0, "host_memavailable_kib": 5000000,
        "prometheus_api_up": 1, "prometheus_kube_up": 1}) + "\n" for i in range(10)))
    (raw / f"{name}-prom-raw.jsonl").write_text("".join(json.dumps({
        "timestamp": (start + timedelta(seconds=10*i)).isoformat(), "experiment_id": name,
        "vector": [{"metric": {"__name__": "up", "job": job}, "value": [0, "1"]}
                   for job in ("cloudclue-stft-worker", "cloudclue-asr-worker")]}) + "\n"
        for i in range(10)))
    (raw / f"{name}-api-events.jsonl").write_text("".join(json.dumps({
        "timestamp": (start + timedelta(seconds=at)).isoformat(), "epoch": (start + timedelta(seconds=at)).timestamp(),
        "experiment_id": name, "route": "stft_arrival", "status": 200}) + "\n" for at in (30, 60)))
    tasks = root / "tasks.jsonl"
    tasks.write_text("")
    subprocess.run([sys.executable, str(processor), "--raw-dir", str(raw), "--task-jsonl", str(tasks), "--out-dir", str(out)],
                   check=True, capture_output=True, text=True)
    with (out / "workload_labels.csv").open(newline="") as stream:
        labels = list(csv.DictReader(stream))
    assert len(labels) == 5
    assert labels[0]["stft_arrivals_future_30s"] == "1"  # right boundary at +30 included
    assert labels[0]["stft_arrivals_future_60s"] == "2"
    assert labels[3]["stft_arrivals_future_30s"] == "1"  # event at t excluded; +30 included
    assert all(int(row["api_requests_future_60s"]) >= int(row["api_requests_future_30s"]) for row in labels)
print("label_window_check=passed; disposable synthetic timestamps were not placed in delivery data")
