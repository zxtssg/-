"""5-second monitor: queue depth plus real deployment replicas/ready."""
import argparse
import csv
import json
import urllib.request
from pathlib import Path

API = "http://10.43.36.183:8000"


def api(path, token):
    request = urllib.request.Request(API + path)
    request.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--duration", type=int, default=320)
    args = parser.parse_args()
    token = Path(args.token_file).read_text().strip()
    import time
    end = time.time() + args.duration
    rows = []
    while time.time() < end:
        started = time.time()
        try:
            queues = api("/api/ops/queue", token)["queues"]
            pending = queues["asr"]["pending"]
            running = queues["asr"]["running"]
            oldest = queues["asr"]["oldest_pending_wait_seconds"]
            rows.append([round(started, 3), pending, running, round(oldest, 3), 1])
        except Exception:  # noqa: BLE001
            rows.append([round(started, 3), 0, 0, 0, 0])
        time.sleep(max(0.2, 5.0 - (time.time() - started)))
    with open(args.out, "w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["epoch", "asr_pending", "asr_running", "asr_oldest_wait", "ok"])
        writer.writerows(rows)


if __name__ == "__main__":
    main()
