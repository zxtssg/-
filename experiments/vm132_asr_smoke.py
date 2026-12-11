"""One real HTTP -> MySQL -> ASR Worker -> board smoke test on vm-132."""
import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path


def request(base, method, path, token=None, payload=None, parse_json=True):
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as response:
        body = response.read()
        return (json.loads(body) if body else None) if parse_json else body


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    base = args.api_url.rstrip('/')
    ready = request(base, 'GET', '/api/ready')
    room = request(base, 'POST', '/api/rooms', payload={'name': 'VM132 ASR smoke'})
    code, token = room['code'], room['token']
    request(base, 'POST', f'/api/rooms/{code}/role', token, {'role': 'listener'})
    audio = request(base, 'GET', f'/api/rooms/{code}/speech-evidence/night-shift-en', token, parse_json=False)
    if not audio:
        raise RuntimeError('Speech evidence was empty')
    submitted_at = time.monotonic()
    task = request(base, 'POST', f'/api/rooms/{code}/analysis/asr', token, {'audio_id': 'night-shift-en'})
    deadline = submitted_at + 300
    while time.monotonic() < deadline:
        result = request(base, 'GET', f"/api/rooms/{code}/analysis/{task['id']}", token)
        if result['status'] in ('succeeded', 'failed'):
            break
        time.sleep(2)
    else:
        raise TimeoutError('ASR task did not finish in 300 seconds')
    if result['status'] != 'succeeded' or not result.get('transcription') or not result.get('segments'):
        raise RuntimeError(f"ASR task failed: {result.get('error')}; status={result['status']}")
    elapsed = time.monotonic() - submitted_at
    request(base, 'POST', f"/api/rooms/{code}/analysis/{task['id']}/publish", token, {})
    board = request(base, 'GET', f'/api/rooms/{code}/board', token)
    card = next((c for c in board['cards'] if c['id'] == f"A{task['id']}"), None)
    if not card or result['transcription'] not in card['content']:
        raise RuntimeError('Published ASR result was not visible on the board')
    report = {
        'environment': 'vm-132 K3s, real HTTP/MySQL/ASR worker',
        'api_ready': ready,
        'task_status': result['status'],
        'model_version': result.get('model_version'),
        'audio_duration_seconds': result.get('audio_duration'),
        'queue_wait_seconds': result.get('queue_wait_time'),
        'worker_duration_seconds': result.get('duration_seconds'),
        'end_to_end_seconds': elapsed,
        'rtf_worker': (result['duration_seconds'] / result['audio_duration']
                       if result.get('duration_seconds') is not None and result.get('audio_duration') else None),
        'segments_count': len(result['segments']),
        'audio_bytes': len(audio),
        'transcription_present': True,
        'published_to_board': True,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
