"""Submit isolated real ASR room tasks and measure one run's queue/throughput."""
import argparse
import csv
import json
import statistics
import subprocess
import time
import urllib.request
from pathlib import Path


def api(base, method, path, token=None, payload=None):
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(base + path, headers=headers, data=data, method=method)
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def guard():
    available = next(int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
                     if line.startswith('MemAvailable:'))
    if available < 2097152:
        raise RuntimeError(f'MemAvailable below 2GiB: {available} KiB')
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'correct-backend.service']).returncode:
        raise RuntimeError('Protected service inactive')
    with urllib.request.urlopen('http://127.0.0.1:8000/', timeout=5) as response:
        if response.status != 200:
            raise RuntimeError(f'Protected service HTTP {response.status}')


def p95(values):
    values = sorted(values)
    point = .95 * (len(values) - 1)
    low = int(point)
    return values[low] * (1 - point + low) + values[min(low + 1, len(values)-1)] * (point - low)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--workers', type=int, required=True)
    parser.add_argument('--run-id', type=int, required=True)
    parser.add_argument('--tasks', type=int, default=20)
    parser.add_argument('--output-prefix', required=True)
    args = parser.parse_args()
    base = args.api_url.rstrip('/')
    guard()
    pending = []
    begun = time.monotonic()
    for number in range(args.tasks):
        room = api(base, 'POST', '/api/rooms', payload={'name': f'VM132 scaling w{args.workers} r{args.run_id} n{number}'})
        code, token = room['code'], room['token']
        api(base, 'POST', f'/api/rooms/{code}/role', token, {'role': 'listener'})
        submitted = api(base, 'POST', f'/api/rooms/{code}/analysis/asr', token,
                        {'audio_id': 'night-shift-en'})
        pending.append({'task_id': submitted['id'], 'code': code, 'token': token,
                        'submitted_at': time.monotonic(), 'status': 'pending'})
    deadline = begun + 600
    while any(item['status'] == 'pending' for item in pending):
        guard()
        if time.monotonic() > deadline:
            raise TimeoutError('20 ASR tasks did not complete within 600 seconds')
        for item in pending:
            if item['status'] != 'pending':
                continue
            result = api(base, 'GET', f"/api/rooms/{item['code']}/analysis/{item['task_id']}", item['token'])
            if result['status'] in ('succeeded', 'failed'):
                item['status'] = result['status']
                item['finished_at'] = time.monotonic()
                item['queue_wait_seconds'] = result.get('queue_wait_time')
                item['worker_duration_seconds'] = result.get('duration_seconds')
                item['error'] = result.get('error')
        if any(item['status'] == 'pending' for item in pending):
            time.sleep(1)
    ended = time.monotonic()
    guard()
    rows = [{k: v for k, v in item.items() if k not in ('code', 'token')}
            for item in pending]
    for row in rows:
        row['end_to_end_seconds_observed'] = row['finished_at'] - row['submitted_at']
    success = sum(row['status'] == 'succeeded' for row in rows)
    waits = [float(row['queue_wait_seconds']) for row in rows if row['queue_wait_seconds'] is not None]
    summary = {'workers': args.workers, 'total_cpu_budget_millicores': 1000,
               'run_id': args.run_id, 'submitted': len(rows), 'completed': success,
               'failed': len(rows)-success, 'total_completion_seconds': ended-begun,
               'throughput_tasks_per_second': success/(ended-begun),
               'mean_queue_wait_seconds': statistics.mean(waits) if waits else None,
               'p95_queue_wait_seconds': p95(waits) if waits else None,
               'audio_id': 'night-shift-en', 'audio_duration_seconds': 17.2868125,
               'dataset_note': '20 separate rooms, identical in-game audio evidence; no task deduplication'}
    prefix = Path(args.output_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    with prefix.with_suffix('.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    prefix.with_suffix('.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, indent=2), flush=True)
    if success != len(rows):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
