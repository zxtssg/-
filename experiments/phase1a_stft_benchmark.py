"""20 genuine STFT jobs through the isolated local API and existing Worker."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import time
import ctypes
import os
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
DELIVERY = ROOT / "cloudclue_phase1a_delivery"
sys.path.insert(0, str(BACKEND))


def rss_bytes() -> int | None:
    if os.name == "nt":
        class Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        values = Counters()
        values.cb = ctypes.sizeof(values)
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),
            ctypes.byref(values), values.cb)
        return int(values.WorkingSetSize) if ok else None
    try:
        import resource
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)
    except Exception:
        return None


def main() -> None:
    temp = tempfile.TemporaryDirectory(prefix="phase1a-stft-")
    os.environ["DATABASE_URL"] = "sqlite:///" + (Path(temp.name) / "stft.sqlite3").as_posix()
    os.environ["AUTO_CREATE_SCHEMA"] = "1"
    import main as api
    import forensics

    client = TestClient(api.app)
    rows = []
    try:
        identities = []
        for room_ix in range(2):
            created = client.post("/api/rooms", json={"name": f"基准听众{room_ix}"})
            created.raise_for_status()
            room = created.json()
            headers = {"Authorization": "Bearer " + room["token"]}
            role = client.post(f"/api/rooms/{room['code']}/role", json={"role": "listener"}, headers=headers)
            role.raise_for_status()
            identities.append((room["code"], headers))

        for ix in range(20):
            code, headers = identities[ix // 10]
            start = (ix % 10) * 0.5
            method = ("mix", "left", "right", "difference")[ix % 4]
            body = {"start": start, "end": start + 2, "method": method}
            t0 = time.perf_counter()
            created = client.post(f"/api/rooms/{code}/analysis", json=body, headers=headers)
            created.raise_for_status()
            job = created.json()
            if not forensics.run_once():
                raise RuntimeError(f"worker did not claim task {job['id']}")
            response = client.get(f"/api/rooms/{code}/analysis/{job['id']}", headers=headers)
            response.raise_for_status()
            result = response.json()
            if result["status"] != "succeeded":
                raise RuntimeError(f"task {job['id']} failed: {result.get('error')}")
            rows.append({
                "instance": ix + 1,
                "task_id": job["id"],
                "analysis_start_seconds": start,
                "analysis_end_seconds": start + 2,
                "method": method,
                "task_type": result["task_type"],
                "status": result["status"],
                "queue_wait_seconds": result["queue_wait_time"],
                "worker_compute_seconds": result["duration_seconds"],
                "end_to_end_seconds": time.perf_counter() - t0,
                "process_rss_bytes": rss_bytes(),
                "waveform_bins": len(result["result"]["waveform"]),
                "heatmap_rows": len(result["result"]["heatmap"]),
                "heatmap_columns": len(result["result"]["heatmap"][0]),
            })
    finally:
        client.close()
        api.engine.dispose()
        temp.cleanup()
    DELIVERY.mkdir(parents=True, exist_ok=True)
    with (DELIVERY / "stft_benchmark.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (DELIVERY / "logs" / "stft_benchmark.json").write_text(json.dumps({
        "recorded_at": datetime.now().astimezone().isoformat(),
        "environment": "local Windows, isolated temporary SQLite, in-process TestClient, one real STFT Worker invocation per task",
        "sample_count": len(rows),
        "cache_reuse": "No duplicate request parameters; each row had a unique interval/method combination and a succeeded task ID.",
        "resource_scope": "RSS is whole benchmark process; no OS-level CPU sampling available in this harness.",
        "runs": rows,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"rows": len(rows), "succeeded": sum(r["status"] == "succeeded" for r in rows),
        "csv": str(DELIVERY / "stft_benchmark.csv")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
