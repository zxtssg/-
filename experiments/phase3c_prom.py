"""Pull ASR worker CPU / throttling / memory from Prometheus for each capacity run."""
import csv
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

PROM = "http://10.43.214.77:9090"
ROOT = Path("/home/ubuntu/cloudclue/experiments/phase3c")


def query(expr, start, end, step=5):
    params = urllib.parse.urlencode({"query": expr, "start": start, "end": end, "step": step})
    with urllib.request.urlopen(f"{PROM}/api/v1/query_range?{params}", timeout=20) as response:
        payload = json.load(response)
    if payload.get("status") != "success":
        return []
    result = payload["data"]["result"]
    return result[0]["values"] if result else []


def main():
    windows = list(csv.DictReader((ROOT / "run_windows.csv").open()))
    rows = []
    for window in windows:
        start = int(__import__("datetime").datetime.fromisoformat(window["submit_start"].replace("Z", "+00:00")).timestamp())
        end = int(__import__("datetime").datetime.fromisoformat(window["drain_end"].replace("Z", "+00:00")).timestamp())
        pod = 'pod=~"asr-worker.*"'
        cpu = query(f'sum(rate(cloudclue_container_cpu_usage_seconds_total{{{pod}}}[30s]))', start, end)
        throttled = query(f'sum(rate(cloudclue_container_cpu_throttled_seconds_total{{{pod}}}[30s]))', start, end)
        memory = query(f'max(cloudclue_container_memory_usage_bytes{{{pod}}})', start, end)
        def mean(points):
            values = [float(v) for _, v in points if v not in ("NaN",)]
            return round(sum(values) / len(values), 4) if values else None
        rows.append({"run_id": window["run_id"], "replicas": window["replicas"], "rate": window["rate"],
                     "cpu_cores_mean": mean(cpu), "cpu_throttled_cores_mean": mean(throttled),
                     "memory_bytes_max": max((float(v) for _, v in memory), default=None),
                     "prom_points_cpu": len(cpu), "prom_points_throttled": len(throttled)})
    out = ROOT / "prometheus_usage.csv"
    with out.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
