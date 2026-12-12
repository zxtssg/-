"""One real ASR API/Worker execution per independent speaker for one resource arm."""
import argparse
import json
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def call(api, method, path, token=None, payload=None):
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(api + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def guard_host():
    fields = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines() if ':' in line)
    available_kib = int(fields['MemAvailable'].split()[0])
    if available_kib < 2 * 1024 * 1024:
        raise RuntimeError(f'Protected memory floor breached: {available_kib} KiB')
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'correct-backend.service']).returncode:
        raise RuntimeError('Protected correct-backend service stopped')
    with urllib.request.urlopen('http://127.0.0.1:8000/', timeout=5) as response:
        if response.status != 200:
            raise RuntimeError(f'Protected service HTTP {response.status}')
    return available_kib


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--api-url', required=True)
    p.add_argument('--catalog', required=True)
    p.add_argument('--arm', choices=['A', 'B', 'C'], required=True)
    p.add_argument('--out', required=True)
    args = p.parse_args()
    out = Path(args.out)
    if out.exists():
        raise SystemExit('Refusing to overwrite existing arm output')
    catalog = json.loads(Path(args.catalog).read_text(encoding='utf-8'))
    if len(catalog) != 40 or len({x['source_id'] for x in catalog}) != 40:
        raise SystemExit('Expected 40 independent speaker sources')
    records = []
    with out.open('x', encoding='utf-8') as stream:
        for item in catalog:
            available_kib = guard_host()
            room = call(args.api_url, 'POST', '/api/rooms', payload={'name': 'P2B TARA ' + item['audio_id']})
            code, token = room['code'], room['token']
            call(args.api_url, 'POST', f'/api/rooms/{code}/role', token, {'role': 'listener'})
            submitted = call(args.api_url, 'POST', f'/api/rooms/{code}/analysis/asr', token,
                             {'audio_id': item['audio_id']})
            deadline = time.monotonic() + 180
            while True:
                result = call(args.api_url, 'GET', f'/api/rooms/{code}/analysis/{submitted["id"]}', token)
                if result['status'] in ('succeeded', 'failed'):
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError(submitted['id'])
                time.sleep(.5)
            row = {'task_id': submitted['id'], 'session_id': code, 'source_id': item['source_id'],
                   'audio_id': item['audio_id'], 'arm': args.arm, 'status': result['status'],
                   'created_at': result.get('created_at'), 'started_at': result.get('started_at'),
                   'finished_at': result.get('finished_at'),
                   'queue_wait_seconds': result.get('queue_wait_time'),
                   'duration_seconds': result.get('duration_seconds'),
                   'telemetry': (result.get('result') or {}).get('telemetry'),
                   'host_memavailable_kib_before': available_kib,
                   'finished_observed_at': datetime.now(timezone.utc).isoformat()}
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
            stream.flush()
            records.append(row)
            print(f"{args.arm} {item['audio_id']} {result['status']} task={submitted['id']}", flush=True)
            if result['status'] != 'succeeded' or not row['telemetry']:
                raise RuntimeError(f"ASR task {submitted['id']} failed or lacks telemetry")
    print(json.dumps({'arm': args.arm, 'success': len(records), 'source_count': len({x['source_id'] for x in records})}))


if __name__ == '__main__':
    main()
