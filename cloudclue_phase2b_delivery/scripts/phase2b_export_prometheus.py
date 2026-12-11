"""Export historical, controller-visible counters after the formal runs."""
import argparse
import json
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path


QUERIES = {
    'api_requests': 'sum(game_business_requests_total)',
    'stft_arrivals': 'sum(game_events_total{event="stft_submitted"})',
    'asr_arrivals': 'sum(game_events_total{event="asr_submitted"})',
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--raw-dir', required=True)
    parser.add_argument('--runtime', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    raw = Path(args.raw_dir)
    manifest = json.loads((raw / 'experiment_manifest.json').read_text())
    if len(manifest['runs']) != 24 or any(run['failures'] for run in manifest['runs']):
        raise SystemExit('Formal 24 runs are not complete')
    times = [datetime.fromisoformat(json.loads(line)['timestamp']).timestamp()
             for run in manifest['runs']
             for line in (raw / f"{run['experiment_id']}-snapshots.jsonl").read_text().splitlines() if line]
    if len(times) != 720:
        raise SystemExit(f'Expected 720 true snapshots, got {len(times)}')
    prom = json.loads(Path(args.runtime).read_text())['prom_url'].rstrip('/')
    start, end = min(times) - 30, max(times) + 1
    output = {'query_start_epoch': start, 'query_end_epoch': end, 'step_seconds': 1,
              'prometheus_counter_queries': QUERIES, 'series': {}}
    for name, query in QUERIES.items():
        params = urllib.parse.urlencode({'query': query, 'start': start, 'end': end, 'step': 1})
        with urllib.request.urlopen(prom + '/api/v1/query_range?' + params, timeout=120) as response:
            payload = json.load(response)
        if payload['status'] != 'success' or len(payload['data']['result']) != 1:
            raise RuntimeError(f'{name}: Prometheus returned no single counter series')
        values = [[float(epoch), float(value)] for epoch, value in payload['data']['result'][0]['values']]
        if len(values) < len(times):
            raise RuntimeError(f'{name}: too few historical points')
        output['series'][name] = values
        print(json.dumps({'counter': name, 'points': len(values)}), flush=True)
    Path(args.out).write_text(json.dumps(output, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    main()
