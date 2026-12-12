"""5-second queue monitor for the Phase 3C capacity runs."""
import argparse
import csv
import json
import time
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--interval", type=float, default=5.0)
    args = parser.parse_args()
    token = Path(args.token_file).read_text().strip()
    end = time.time() + args.duration
    with open(args.out, "w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["timestamp", "epoch", "asr_pending", "asr_running", "asr_oldest_wait",
                         "stft_pending", "stft_running", "http_ok", "latency_ms"])
        while time.time() < end:
            started = time.time()
            try:
                request = urllib.request.Request("http://10.43.36.183:8000/api/ops/queue")
                request.add_header("Authorization", "Bearer " + token)
                with urllib.request.urlopen(request, timeout=5) as response:
                    payload = json.load(response)
                queues = payload["queues"]
                writer.writerow([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                 round(started, 3), queues["asr"]["pending"], queues["asr"]["running"],
                                 round(queues["asr"]["oldest_pending_wait_seconds"], 3),
                                 queues["stft"]["pending"], queues["stft"]["running"], 1,
                                 round((time.time() - started) * 1000, 2)])
            except Exception:  # noqa: BLE001
                writer.writerow([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), round(started, 3),
                                 0, 0, 0, 0, 0, 0, None])
            stream.flush()
            time.sleep(max(0.2, args.interval - (time.time() - started)))


if __name__ == "__main__":
    main()
