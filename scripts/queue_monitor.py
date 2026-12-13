"""Queue monitor that writes every sample immediately (fixes the lost-file bug)."""
import argparse
import csv
import json
import time
import urllib.request
from pathlib import Path

API = "http://10.43.36.183:8000"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--duration", type=int, default=330)
    args = parser.parse_args()
    token = Path(args.token_file).read_text().strip()
    end = time.time() + args.duration
    with open(args.out, "w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["epoch", "asr_pending", "asr_running", "asr_oldest_wait", "ok"])
        stream.flush()
        while time.time() < end:
            started = time.time()
            try:
                request = urllib.request.Request(API + "/api/ops/queue")
                request.add_header("Authorization", "Bearer " + token)
                with urllib.request.urlopen(request, timeout=5) as response:
                    queues = json.load(response)["queues"]
                writer.writerow([round(started, 3), queues["asr"]["pending"], queues["asr"]["running"],
                                 round(queues["asr"]["oldest_pending_wait_seconds"], 3), 1])
            except Exception:  # noqa: BLE001
                writer.writerow([round(started, 3), 0, 0, 0, 0])
            stream.flush()
            time.sleep(max(0.2, 5.0 - (time.time() - started)))


if __name__ == "__main__":
    main()
