"""Phase2B: preserve raw files, then build controller-observable and audit fields."""
import argparse
import bisect
import csv
import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone

import pandas as pd


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--raw-dir', required=True)
    p.add_argument('--task-jsonl', required=True)
    p.add_argument('--prom-counters', required=True)
    p.add_argument('--out-dir', required=True)
    args = p.parse_args()
    raw, out = Path(args.raw_dir), Path(args.out_dir)
    subprocess.run([sys.executable, str(Path(__file__).with_name('phase2a_process.py')),
                    '--raw-dir', str(raw), '--task-jsonl', args.task_jsonl, '--out-dir', str(out)], check=True)
    manifest = json.loads((raw / 'experiment_manifest.json').read_text(encoding='utf-8'))
    frame = pd.read_csv(out / 'workload_timeseries.csv')
    counter_export = json.loads(Path(args.prom_counters).read_text(encoding='utf-8'))
    counters = {}
    for name in ('api_requests', 'stft_arrivals', 'asr_arrivals'):
        points = counter_export['series'][name]
        counters[name] = ([item[0] for item in points], [item[1] for item in points])
    def counter_at(name, epoch):
        times, values = counters[name]
        index = bisect.bisect_right(times, epoch) - 1
        if index < 0:
            # Prometheus omits an unseen request label before its first event.
            return 0.0
        return values[index]
    audit = []
    metric_events = ('evidence_access', 'clue_shared', 'role_selected', 'report_shared', 'conclusion_submitted')
    for run in manifest['runs']:
        name = run['experiment_id']
        vectors = read_jsonl(raw / f'{name}-prom-raw.jsonl')
        events = read_jsonl(raw / f'{name}-api-events.jsonl')
        previous = {}
        for entry in vectors:
            now = {sample['metric'].get('event'): float(sample['value'][1])
                   for sample in entry['vector'] if sample['metric'].get('__name__') == 'game_events_total'}
            deltas = {event: (now.get(event, 0) if now.get(event, 0) < previous.get(event, now.get(event, 0))
                              else now.get(event, 0) - previous.get(event, now.get(event, 0)))
                      for event in metric_events}
            previous = now
            epoch = pd.Timestamp(entry['timestamp']).timestamp()
            scrape_latest = max((float(sample['value'][0]) for sample in entry['vector']), default=epoch)
            recent = [event for event in events if epoch-10 < event['epoch'] <= epoch and event['status'] is not None]
            audit.append({'experiment_id': name, 'timestamp': entry['timestamp'],
                          'feature_available_epoch': max(epoch, scrape_latest) + .5,
                          **{f'prom_{kind}_10s': max(0, counter_at(kind, epoch) -
                              counter_at(kind, epoch - 10))
                             for kind in ('api_requests', 'stft_arrivals', 'asr_arrivals')},
                          'metric_evidence_access_10s': deltas['evidence_access'],
                          'metric_clue_share_10s': deltas['clue_shared'],
                          'metric_role_select_10s': deltas['role_selected'],
                          'metric_report_share_10s': deltas['report_shared'],
                          'metric_conclusion_10s': deltas['conclusion_submitted'],
                          'metric_game_actions_10s': sum(deltas.values()),
                          'experiment_room_creates_10s_audit_only': sum(e['route']=='room_create' for e in recent),
                          'experiment_result_polls_10s_audit_only': sum(e['route']=='task_poll' for e in recent),
                          'experiment_task_submits_10s_audit_only': sum(e['route'] in ('stft_arrival','asr_arrival') for e in recent)})
    extra = pd.DataFrame(audit)
    frame = frame.merge(extra, on=['experiment_id','timestamp'], validate='one_to_one')
    assert len(frame) == len(extra)
    frame['original_snapshot_timestamp_audit_only'] = frame['timestamp']
    frame['timestamp'] = pd.to_datetime(frame['feature_available_epoch'], unit='s', utc=True).dt.strftime('%Y-%m-%dT%H:%M:%S.%f+00:00')
    labels = []
    for run in manifest['runs']:
        name = run['experiment_id']
        events = read_jsonl(raw / f'{name}-api-events.jsonl')
        finished = datetime.fromisoformat(run['finished_at']).timestamp()
        for _, row in frame[frame.experiment_id == name].iterrows():
            t = row['feature_available_epoch']
            if t + 60 > finished:
                continue
            def future(route, horizon):
                return sum(t < event['epoch'] <= t+horizon and event['status'] is not None and
                           (route is None or (event['route'] == route and event['status'] == 200))
                           for event in events)
            labels.append({'timestamp': row['timestamp'], 'experiment_id': name,
                           'api_requests_future_30s': future(None, 30),
                           'api_requests_future_60s': future(None, 60),
                           'stft_arrivals_future_30s': future('stft_arrival', 30),
                           'stft_arrivals_future_60s': future('stft_arrival', 60),
                           'asr_arrivals_future_30s': future('asr_arrival', 30),
                           'asr_arrivals_future_60s': future('asr_arrival', 60)})
    frame.to_csv(out / 'workload_timeseries.csv', index=False)
    pd.DataFrame(labels).to_csv(out / 'workload_labels.csv', index=False)
    starts = frame.groupby('experiment_id', sort=False).first()
    quality = {'snapshots': len(frame), 'complete_future_labels': len(labels),
               'controller_load_features_from': 'historical Prometheus counters, not workload generator events',
               'prom_counter_resets': {name: sum(right < left for left, right in
                   zip(values, values[1:])) for name, (_, values) in counters.items()},
               'history_counter_missing_values': int(frame[[f'prom_{kind}_10s' for kind in
                   ('api_requests', 'stft_arrivals', 'asr_arrivals')]].isna().sum().sum()),
               'max_feature_cutoff_delay_seconds': float((frame.feature_available_epoch -
                   pd.to_datetime(frame.original_snapshot_timestamp_audit_only).astype('int64') / 1e9).max()),
               'run_starts_short_window_nonzero': int((starts.game_active_players_60s != 0).sum()),
               'run_starts_legacy_active_players_nonzero': int((starts.active_players != 0).sum()),
               'run_starts_legacy_revealed_rooms_nonzero': int((starts.stage_revealed != 0).sum()),
               'max_legacy_revealed_rooms_at_run_start': float(starts.stage_revealed.max()),
               'controller_metric_fields': [x for x in extra if x.startswith('metric_')],
               'audit_only_fields': [x for x in extra if x.endswith('_audit_only')]}
    (out / 'phase2b_quality.json').write_text(json.dumps(quality, indent=2) + '\n')
    print(json.dumps(quality))


if __name__ == '__main__':
    main()
