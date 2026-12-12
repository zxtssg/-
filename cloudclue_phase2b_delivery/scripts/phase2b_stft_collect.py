"""Collect the Phase 2B STFT cost dataset through the real API and worker.

Twelve independent LibriSpeech speakers (WAV sources) are analysed with several
n_fft / hop_length / interval / channel-method combinations. Every row is a real
API submission executed by the deployed STFT worker Pod; nothing is simulated.
"""
import argparse
import json
import time
import urllib.request
from pathlib import Path

COMBOS = [
    # (interval_seconds_cap, method, n_fft, hop_divisor)
    (2.0, "mix", 256, 2), (3.0, "left", 512, 4), (4.0, "right", 512, 2),
    (6.0, "difference", 1024, 4), (8.0, "mix", 1024, 2), (10.0, "left", 2048, 4),
    (12.0, "right", 2048, 2), (14.0, "mix", 256, 4), (16.0, "difference", 512, 2),
    (18.0, "mix", 1024, 8), (20.0, "left", 2048, 2), (24.0, "mix", 2048, 4),
    (30.0, "right", 1024, 2),
]


def call(api, method, path, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(api + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeat-per-config", type=int, default=1)
    args = parser.parse_args()
    out = Path(args.out)
    if out.exists():
        raise SystemExit("Refusing to overwrite existing STFT dataset")
    catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8"))
    if len(catalog) < 10:
        raise SystemExit("Expected at least ten independent STFT sources")
    rows = []
    with out.open("x", encoding="utf-8") as stream:
        for item in catalog:
            for cap, method, n_fft, hop_divisor in COMBOS:
                for repeat in range(args.repeat_per_config):
                    end = round(min(cap, item["duration_seconds"]), 3)
                    start = 0.0 if end >= 1.5 else 0.0
                    if end - start < 0.25:
                        continue
                    room = call(args.api_url, "POST", "/api/rooms", payload={"name": f"P2B STFT {item['audio_id']}"})
                    code, token = room["code"], room["token"]
                    call(args.api_url, "POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
                    payload = {"start": start, "end": end, "method": method,
                               "audio_id": item["audio_id"], "n_fft": n_fft,
                               "hop_length": max(32, n_fft // hop_divisor)}
                    submitted = call(args.api_url, "POST", f"/api/rooms/{code}/analysis", token, payload)
                    deadline = time.monotonic() + 180
                    while True:
                        result = call(args.api_url, "GET", f"/api/rooms/{code}/analysis/{submitted['id']}", token)
                        if result["status"] in ("succeeded", "failed"):
                            break
                        if time.monotonic() > deadline:
                            raise TimeoutError(submitted["id"])
                        time.sleep(0.3)
                    telemetry = (result.get("result") or {}).get("telemetry") or {}
                    if result["status"] != "succeeded" or "cpu_time_seconds" not in telemetry:
                        raise RuntimeError(f"STFT task {submitted['id']} failed: {result.get('error')}")
                    row = {
                        "task_id": submitted["id"], "session_id": code, "task_type": "stft",
                        "status": result["status"], "success": True, "repeat": repeat,
                        "source_id": item["source_id"], "audio_id": item["audio_id"],
                        "created_at": result["created_at"], "started_at": result["started_at"],
                        "finished_at": result["finished_at"],
                        "queue_wait_seconds": result["queue_wait_time"],
                        "execution_seconds": result["duration_seconds"],
                        "cpu_time_seconds": telemetry["cpu_time_seconds"],
                        "analysis_start_seconds": start, "analysis_end_seconds": end,
                        "analysis_method": method, "n_fft": telemetry["n_fft"],
                        "hop_length": telemetry["hop_length"],
                        "input_bytes": telemetry["input_bytes"],
                        "sample_rate_hz": result["result"]["sample_rate"],
                        "input_channels": result["result"]["channels"],
                        "audio_duration_seconds": item["duration_seconds"],
                        "worker_cpu_limit_millicores": telemetry.get("worker_cpu_limit_millicores"),
                        "worker_memory_limit_mib": telemetry.get("worker_memory_limit_mib"),
                        "worker_threads": telemetry.get("worker_threads"),
                        "worker_replica_count": telemetry.get("worker_replica_count"),
                        "task_container_memory_peak_bytes": telemetry.get("task_container_memory_peak_bytes"),
                        "memory_attribution": telemetry.get("memory_attribution"),
                        "cold_start": telemetry.get("cold_start"),
                    }
                    stream.write(json.dumps(row) + "\n")
                    stream.flush()
                    rows.append(row)
                    print(f"{item['audio_id']} n_fft={n_fft} hop={row['hop_length']} "
                          f"int={end} {method} cpu={row['cpu_time_seconds']:.3f}s", flush=True)
    print(json.dumps({"rows": len(rows), "sources": len({row['source_id'] for row in rows}),
                      "params": len({(row['n_fft'], row['hop_length'], row['analysis_method']) for row in rows})}))


if __name__ == "__main__":
    main()
