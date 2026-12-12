"""Consolidate the 3 raw vm-132 K3s Whisper arm CSVs without inventing measurements."""
import csv
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMITS = {'A': ('500m', '512Mi'), 'B': ('1000m', '512Mi'), 'C': ('2000m', '768Mi')}


def percentile(values, percent):
    values = sorted(values)
    position = (len(values) - 1) * percent / 100
    low = int(position)
    fraction = position - low
    return values[low] * (1 - fraction) + values[min(low + 1, len(values) - 1)] * fraction


raw = {}
for arm in LIMITS:
    path = ROOT / 'logs' / f'whisper-arm-{arm.lower()}.csv'
    with path.open(newline='', encoding='utf-8') as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 20 or len({row['audio_id'] for row in rows}) != 20:
        raise RuntimeError(f'{arm} needs 20 distinct actual rows, found {len(rows)}')
    if any(row['status'] != 'succeeded' or row['arm'] != arm for row in rows):
        raise RuntimeError(f'{arm} contains a failed or mismatched row')
    raw[arm] = rows
if len({frozenset(r['audio_id'] for r in rows) for rows in raw.values()}) != 1:
    raise RuntimeError('Audio sets differ between arms')

consolidated = []
summary = []
for arm, rows in raw.items():
    cpu_limit, memory_limit = LIMITS[arm]
    times = [float(row['inference_wall_seconds']) for row in rows]
    durations = [float(row['audio_duration_seconds']) for row in rows]
    peak = max(int(row['cgroup_memory_peak_sampled_10ms_bytes']) for row in rows)
    throttled = sum(int(row['cgroup_throttled_usec']) for row in rows) / 1e6
    cpu_time = sum(int(row['cgroup_cpu_usage_usec']) for row in rows) / 1e6
    for row in rows:
        consolidated.append({**row, 'cpu_limit': cpu_limit, 'memory_limit': memory_limit,
            'cpu_seconds': int(row['cgroup_cpu_usage_usec']) / 1e6,
            'throttled_seconds': int(row['cgroup_throttled_usec']) / 1e6,
            'peak_memory_mib_sampled': int(row['cgroup_memory_peak_sampled_10ms_bytes']) / 1048576,
            'pod_ready_seconds': '', 'task_total_seconds': ''})
    summary.append({
        'arm': arm, 'cpu_limit': cpu_limit, 'memory_limit': memory_limit,
        'cpu_threads': rows[0]['cpu_threads'], 'success': 20, 'tasks': 20,
        'audio_total_seconds': sum(durations), 'inference_total_seconds': sum(times),
        'inference_mean_seconds': statistics.mean(times),
        'inference_p95_seconds': percentile(times, 95),
        'rtf_total': sum(times) / sum(durations),
        'model_load_seconds': rows[0]['model_load_seconds'],
        'cold_process_to_model_ready_seconds': rows[0]['cold_process_to_model_ready_seconds'],
        'cgroup_cpu_total_seconds': cpu_time, 'cgroup_throttled_total_seconds': throttled,
        'cgroup_memory_peak_sampled_mib': peak / 1048576,
        'memory_peak_method': rows[0]['cgroup_memory_peak_method'],
        'pod_ready_seconds': '', 'task_total_seconds': '',
    })

for filename, records in [('whisper_benchmark.csv', consolidated), ('whisper_arm_summary.csv', summary)]:
    with (ROOT / filename).open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
for item in summary:
    print(f"{item['arm']}: 20/20, mean={item['inference_mean_seconds']:.3f}s, "
          f"p95={item['inference_p95_seconds']:.3f}s, RTF={item['rtf_total']:.3f}, "
          f"throttled={item['cgroup_throttled_total_seconds']:.1f}s, "
          f"sampled_peak={item['cgroup_memory_peak_sampled_mib']:.1f}MiB")
