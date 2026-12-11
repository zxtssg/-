"""Per-task measurements and fixed-cardinality container metrics.

Only process CPU deltas are attributable to a serial task. Cgroup counters
include readiness probes and are exported separately as container telemetry.
"""
from __future__ import annotations

import os
import time
import wave
from pathlib import Path


def task_clock() -> tuple[float, float]:
    return time.perf_counter(), time.process_time()


def task_cost(before: tuple[float, float]) -> dict[str, float]:
    return {
        "wall_seconds": max(0.0, time.perf_counter() - before[0]),
        "cpu_time_seconds": max(0.0, time.process_time() - before[1]),
    }


def wav_features(path: Path) -> dict[str, int | float]:
    if path.suffix.lower() == ".flac":
        # FLAC STREAMINFO is the first metadata block; read only its fixed
        # header so input features are available before inference starts.
        with path.open("rb") as source:
            header = source.read(42)
        if len(header) < 42 or header[:4] != b"fLaC" or header[4] & 0x7f:
            raise ValueError("Invalid FLAC STREAMINFO")
        block_size = int.from_bytes(header[5:8], "big")
        if block_size < 34:
            raise ValueError("Incomplete FLAC STREAMINFO")
        fields = int.from_bytes(header[18:26], "big")
        sample_rate = (fields >> 44) & ((1 << 20) - 1)
        channels = ((fields >> 41) & 7) + 1
        total_samples = fields & ((1 << 36) - 1)
        if not sample_rate or not total_samples:
            raise ValueError("FLAC sample rate or duration unavailable")
        return {
            "audio_duration_seconds": total_samples / sample_rate,
            "sample_rate_hz": sample_rate,
            "input_channels": channels,
            "input_bytes": path.stat().st_size,
        }
    with wave.open(str(path), "rb") as source:
        return {
            "audio_duration_seconds": source.getnframes() / source.getframerate(),
            "sample_rate_hz": source.getframerate(),
            "input_channels": source.getnchannels(),
            "input_bytes": path.stat().st_size,
        }


def worker_config(default_threads: int = 1) -> dict[str, int | str | None]:
    return {
        "worker_cpu_limit_millicores": int(os.getenv("WORKER_CPU_LIMIT_MILLICORES", "0")) or None,
        "worker_memory_limit_mib": int(os.getenv("WORKER_MEMORY_LIMIT_MIB", "0")) or None,
        "worker_threads": int(os.getenv("WHISPER_CPU_THREADS", str(default_threads))),
        "worker_replica_count": int(os.getenv("WORKER_REPLICA_COUNT", "0")) or None,
    }


def cgroup_metrics() -> dict[str, float]:
    root = Path("/sys/fs/cgroup")
    result: dict[str, float] = {}
    try:
        for line in (root / "cpu.stat").read_text().splitlines():
            key, value = line.split()
            if key in ("usage_usec", "throttled_usec"):
                result[f"container_cpu_{key}"] = int(value) / 1_000_000
        result["container_memory_bytes"] = int((root / "memory.current").read_text())
    except (OSError, ValueError):
        pass
    return result


def cgroup_prometheus() -> str:
    values = cgroup_metrics()
    mapping = {"container_cpu_usage_usec": ("cloudclue_container_cpu_usage_seconds_total", "counter"),
               "container_cpu_throttled_usec": ("cloudclue_container_cpu_throttled_seconds_total", "counter"),
               "container_memory_bytes": ("cloudclue_container_memory_usage_bytes", "gauge")}
    lines = []
    for source, (metric, kind) in mapping.items():
        if source in values:
            lines.extend((f"# TYPE {metric} {kind}", f"{metric} {values[source]}"))
    return "\n".join(lines) + ("\n" if lines else "")


def serve_metrics(port: int = 9100) -> None:
    """Start a tiny daemon HTTP server for a worker process, no auth/data APIs."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path != "/metrics":
                self.send_error(404)
                return
            payload = cgroup_prometheus().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, name="worker-metrics", daemon=True).start()
