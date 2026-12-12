"""Run the fixed Phase 1A WAV corpus inside a CPU-limited K3s Job."""
import argparse
import csv
import os
import sys
import threading
import time
from pathlib import Path

import psutil

sys.path.insert(0, '/app')


def cgroup(root=Path('/sys/fs/cgroup')):
    cpu = {}
    for line in (root / 'cpu.stat').read_text().splitlines():
        key, value = line.split()
        cpu[key] = int(value)
    peak_file = root / 'memory.peak'
    peak = int(peak_file.read_text()) if peak_file.exists() else None
    return cpu, int((root / 'memory.current').read_text()), peak


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--arm', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    files = sorted(Path('/corpus').glob('speech-*.wav'))
    if len(files) != 20:
        raise RuntimeError(f'Expected 20 existing WAVs, found {len(files)}')
    from ai_services.asr import ASRService
    started = time.perf_counter()
    service = ASRService.load()
    cold_wall = time.perf_counter() - started
    process = psutil.Process()
    rows = []
    for path in files:
        cpu_before, memory_before, _ = cgroup()
        sampled_peak = [memory_before]
        stop = threading.Event()
        def sample_memory():
            while not stop.wait(0.01):
                try:
                    sampled_peak[0] = max(sampled_peak[0], int(Path('/sys/fs/cgroup/memory.current').read_text()))
                except OSError:
                    pass
        watcher = threading.Thread(target=sample_memory, daemon=True)
        watcher.start()
        rss_before = process.memory_info().rss
        began = time.perf_counter()
        try:
            result = service.transcribe(path)
            status, error = 'succeeded', ''
        except Exception as exc:
            result = {}
            status, error = 'failed', repr(exc)
        wall = time.perf_counter() - began
        stop.set()
        watcher.join()
        cpu_after, memory_after, memory_peak = cgroup()
        sampled_peak[0] = max(sampled_peak[0], memory_after)
        duration = result.get('audio_duration')
        rows.append({
            'arm': args.arm, 'audio_id': path.stem, 'audio_bytes': path.stat().st_size,
            'model_version': service.model_version, 'cpu_threads': os.getenv('WHISPER_CPU_THREADS'),
            'model_load_seconds': service.loading_seconds, 'cold_process_to_model_ready_seconds': cold_wall,
            'audio_duration_seconds': duration, 'inference_wall_seconds': wall,
            'rtf': wall / duration if duration else '', 'status': status, 'error': error,
            'segments_count': len(result.get('segments', [])),
            'cgroup_cpu_usage_usec': cpu_after.get('usage_usec', 0) - cpu_before.get('usage_usec', 0),
            'cgroup_throttled_usec': cpu_after.get('throttled_usec', 0) - cpu_before.get('throttled_usec', 0),
            'cgroup_nr_throttled': cpu_after.get('nr_throttled', 0) - cpu_before.get('nr_throttled', 0),
            'cgroup_memory_before_bytes': memory_before,
            'cgroup_memory_after_bytes': memory_after,
            'cgroup_memory_peak_since_pod_start_bytes': memory_peak if memory_peak is not None else '',
            'cgroup_memory_peak_sampled_10ms_bytes': sampled_peak[0],
            'cgroup_memory_peak_method': 'kernel_memory.peak' if memory_peak is not None else 'memory.current_sampled_10ms',
            'process_rss_before_bytes': rss_before,
            'process_rss_after_bytes': process.memory_info().rss,
        })
        print(f'{args.arm} {path.name} {status} wall={wall:.3f}s', flush=True)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    success = sum(row['status'] == 'succeeded' for row in rows)
    print(f'arm={args.arm} success={success}/20 csv={output}', flush=True)
    if success != 20:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
