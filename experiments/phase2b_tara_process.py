"""Combine true task outputs and source catalog; retain arm-level pod evidence."""
import argparse
import csv
import json
from datetime import datetime
from pathlib import Path


def timestamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def counters(path):
    output = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            output[parts[0]] = int(parts[1])
        elif len(parts) == 1 and parts[0].isdigit():
            output['memory_peak_bytes'] = int(parts[0])
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--raw-dir', required=True)
    parser.add_argument('--catalog', required=True)
    parser.add_argument('--out-dir', required=True)
    args = parser.parse_args()
    raw, out = Path(args.raw_dir), Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    catalog = {item['audio_id']: item for item in json.loads(Path(args.catalog).read_text(encoding='utf-8'))}
    rows, pods = [], []
    for arm in 'ABC':
        records = [json.loads(line) for line in (raw / f'tasks-{arm}.jsonl').read_text().splitlines() if line]
        if len(records) != 40 or len({record['source_id'] for record in records}) != 40:
            raise ValueError(f'Arm {arm}: expected 40 distinct real source tasks')
        pod = json.loads((raw / f'pod-{arm}.json').read_text())['items']
        if len(pod) != 1: raise ValueError(f'Arm {arm}: expected one Pod')
        pod = pod[0]
        ready = next(condition for condition in pod['status']['conditions'] if condition['type'] == 'Ready')
        pods.append({'arm': arm, 'pod': pod['metadata']['name'],
                     'creation_timestamp': pod['metadata']['creationTimestamp'],
                     'ready_timestamp': ready['lastTransitionTime'],
                     'pod_ready_seconds': (timestamp(ready['lastTransitionTime']) -
                                           timestamp(pod['metadata']['creationTimestamp'])).total_seconds(),
                     'container_started_at': pod['status']['containerStatuses'][0]['state']['running']['startedAt']})
        before = counters(raw / f'cgroup-before-{arm}.txt')
        after = counters(raw / f'cgroup-after-{arm}.txt')
        host_before = counters(raw / f'host-before-{arm}.txt')
        host_after = counters(raw / f'host-after-{arm}.txt')
        # Kernel 5.15 cgroup v2 exposes no memory.peak file, so fall back to the
        # 20 ms per-task container sampling already recorded by the worker.
        task_peak = max((record['telemetry'].get('task_container_memory_peak_bytes') or 0)
                        for record in records if record.get('telemetry')) or None
        pods[-1].update({'memory_peak_bytes': after.get('memory_peak_bytes') or task_peak,
                         'memory_peak_source': 'cgroup_memory_peak_file' if after.get('memory_peak_bytes')
                         else 'max_sampled_task_container_memory',
                         'cpu_throttled_seconds_delta':
                             (after['throttled_usec'] - before['throttled_usec']) / 1e6
                             if 'throttled_usec' in after and 'throttled_usec' in before else
                             (after['throttled_time'] - before['throttled_time']) / 1e9
                             if 'throttled_time' in after and 'throttled_time' in before else None,
                         'swapin_pages_delta': host_after.get('pswpin', 0) - host_before.get('pswpin', 0),
                         'swapout_pages_delta': host_after.get('pswpout', 0) - host_before.get('pswpout', 0),
                         'host_memavailable_kib_after': host_after.get('MemAvailable:')})
        for record in records:
            item = catalog[record['audio_id']]
            telemetry = record['telemetry'] or {}
            if record['status'] != 'succeeded' or not telemetry.get('cpu_time_seconds'):
                raise ValueError(f"Arm {arm}: failed/incomplete task {record['task_id']}")
            if not telemetry.get('task_container_memory_peak_bytes'):
                raise ValueError(f"Arm {arm}: task memory sample missing {record['task_id']}")
            rows.append({'task_id': record['task_id'], 'session_id': record['session_id'],
                         'source_id': item['source_id'], 'audio_id': item['audio_id'],
                         'task_type': 'asr', 'arm': arm, 'success': True,
                         'created_at': record['created_at'], 'started_at': record['started_at'],
                         'finished_at': record['finished_at'],
                         'queue_wait_seconds': record['queue_wait_seconds'],
                         'cpu_time_seconds': telemetry['cpu_time_seconds'],
                         'execution_seconds': record['duration_seconds'],
                         'task_container_memory_peak_bytes': telemetry.get('task_container_memory_peak_bytes'),
                         'memory_attribution': telemetry.get('memory_attribution'),
                         'host_memavailable_kib_before': record.get('host_memavailable_kib_before'),
                         'audio_duration_seconds': item['duration_seconds'],
                         'input_bytes': item['input_size_bytes'], 'sample_rate_hz': item['sample_rate'],
                         'input_channels': 1, 'worker_cpu_limit_millicores': telemetry['worker_cpu_limit_millicores'],
                         'worker_memory_limit_mib': telemetry['worker_memory_limit_mib'],
                         'worker_threads': telemetry['worker_threads'], 'beam_size': telemetry.get('beam_size', 1),
                         'worker_replica_count': telemetry.get('worker_replica_count'),
                         'cold_start': telemetry.get('cold_start'),
                         'model_version': 'tiny@d90ca5fe260221311c53c58e660288d3deb8d356',
                         'original_path_audit_only': item['original_path']})
    if len({row['task_id'] for row in rows}) != 120:
        raise ValueError('Expected 120 distinct real task IDs across arms')
    for filename, data in (('tara_task_records.csv', rows), ('pod_startup_benchmark.csv', pods)):
        with (out / filename).open('w', newline='', encoding='utf-8') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(data[0]))
            writer.writeheader(); writer.writerows(data)
    print(json.dumps({'real_asr_tasks': len(rows), 'speaker_sources': len(catalog), 'pod_arms': len(pods)}))


if __name__ == '__main__':
    main()
