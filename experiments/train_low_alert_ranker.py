"""Train a second offline ranker on development data only; freeze before test."""
from __future__ import annotations
import json
from pathlib import Path
import numpy as np

import train_light_ranker as base
from generate_light_cases import extractor_hashes

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'experiments/datasets'
CASES = DATA / 'light_model_cases'
ART = ROOT / 'experiments/low_alert_study'
SOUNDSCAPE_VALIDATION = {'external_01', 'external_02', 'external_09'}
CONDITIONS = ('none', 'left_055', 'right_055')


def read_json(path):
    return json.loads(path.read_text(encoding='utf8'))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def conservative_threshold(rows, model, quantile=.95):
    """Nearest-rank negative-score quantile; triggering uses strict >."""
    negatives = sorted(base.max_score(row, 'model', model)
                       for row in rows if row['truth'] is None)
    if not negatives or not (0 < quantile <= 1):
        raise ValueError('A valid quantile and negative validation cases are required')
    return negatives[int(np.ceil(len(negatives) * quantile)) - 1]


def load_development():
    satp = read_json(DATA / 'satp/manifest_complete.json')
    soundscape = read_json(DATA / 'soundscape2026/manifest.json')
    selected = {'train': [], 'validation': []}
    paths = []
    sha_sets = {'train': set(), 'validation': set()}
    groups = []
    for x in satp['files']:
        group = x['split']
        if group not in selected:
            raise ValueError('Unexpected SATP split: ' + str(group))
        groups.append((group, x, 'satp_' + Path(x['file']).stem, group))
    for x in soundscape['files']:
        group = 'validation' if x['id'] in SOUNDSCAPE_VALIDATION else 'train'
        groups.append((group, x, 'external_' + x['id'], 'external_holdout'))
    sources = {'train': [], 'validation': []}
    seen = set()
    for group, item, source, original_split in groups:
        path = CASES / original_split / (source + '.json')
        row = read_json(path)
        if (row['source'] != source or row['split'] != original_split or
                row['source_sha256'] != item['sha256'] or
                row['extractor_hashes'] != extractor_hashes() or len(row['cases']) != 36):
            raise ValueError('Invalid development cache: ' + str(path))
        if source in seen or item['sha256'] in sha_sets[group]:
            raise ValueError('Duplicate source in development data: ' + source)
        seen.add(source)
        selected[group].extend(row['cases'])
        sources[group].append(source)
        sha_sets[group].add(item['sha256'])
        paths.append(path)
    if sha_sets['train'] & sha_sets['validation']:
        raise ValueError('Identical source audio in training and validation')
    if (len(sources['train']), len(sources['validation'])) != (32, 5):
        raise ValueError('Unexpected number of development sources')
    return selected, sources, sha_sets, paths


def main():
    ART.mkdir(parents=True, exist_ok=True)
    outputs = [ART / 'model.json', ART / 'validation_report.json', ART / 'freeze.json']
    if any(p.exists() for p in outputs):
        raise FileExistsError('Existing experiment outputs are preserved')
    holdout_path = DATA / 'ihtapark/manifest.json'
    holdout = read_json(holdout_path)
    if len(holdout['files']) != 8:
        raise ValueError('Expected eight new IHTApark recordings')
    selected, sources, hashes, case_paths = load_development()
    test_hashes = {x['sha256'] for x in holdout['files']}
    if len(test_hashes) != 8 or test_hashes & (hashes['train'] | hashes['validation']):
        raise ValueError('Duplicate or overlapping source audio in final test')
    x, y = base.arrays(selected['train'])
    trials = []
    for alpha in base.REGULARIZATION:
        model = base.fit(x, y, alpha)
        cutoff = conservative_threshold(selected['validation'], model)
        result = base.evaluate(selected['validation'], 'model', cutoff, model)
        hits = sum(z['top3_hits'] for z in result['summary'].values())
        alerts = sum(z['background_alerts'] for z in result['summary'].values())
        trials.append((hits, -alerts, alpha, model, cutoff))
        print('DEVELOPMENT alpha=', alpha, 'hits=', hits, 'alerts=', alerts,
              'threshold=', cutoff, flush=True)
    hits, minus_alerts, alpha, model, cutoff = max(trials, key=lambda z: z[:3])
    model.update({'experiment_variant': 'low-alert-v2', 'threshold': cutoff,
                  'selection': 'development top-3 hits, then fewer alerts, then larger L2',
                  'threshold_selection': 'validation background maximum score nearest-rank 95th percentile; strict >',
                  'training_candidate_count': len(y), 'training_positive_candidates': int(y.sum()),
                  'training_sources': sources['train'], 'validation_sources': sources['validation']})
    report = {'train_sources': sources['train'], 'validation_sources': sources['validation'],
              'training_cases': len(selected['train']), 'validation_cases': len(selected['validation']),
              'candidate_count': len(y), 'positive_candidate_count': int(y.sum()),
              'chosen_regularization': alpha, 'chosen_threshold': cutoff,
              'trials': [{'alpha': a, 'top3_hits': h, 'background_alerts': -n, 'threshold': t}
                         for h, n, a, _, t in trials],
              'model': base.evaluate(selected['validation'], 'model', cutoff, model),
              'note': 'Previous external soundscape data is now development data.'}
    write_json(outputs[0], model)
    write_json(outputs[1], report)
    files = [
        'backend/stereo_locator.py', 'backend/stereo_locator_v2.py',
        'backend/stereo_locator_v2_fusion.py', 'backend/stereo_light_ranker.py',
        'experiments/evaluate_real_stereo.py', 'experiments/evaluate_satp_expanded.py',
        'experiments/generate_light_cases.py', 'experiments/train_light_ranker.py',
        'experiments/LOW_ALERT_PROTOCOL.md', 'experiments/train_low_alert_ranker.py',
        'experiments/generate_ihta_low_alert_cases.py', 'experiments/evaluate_low_alert_ranker.py',
        'experiments/light_model_study/model.json', 'experiments/light_model_study/freeze.json',
        'experiments/low_alert_study/model.json', 'experiments/low_alert_study/validation_report.json',
        'experiments/datasets/satp/manifest_complete.json',
        'experiments/datasets/soundscape2026/manifest.json',
        'experiments/datasets/ihtapark/manifest.json',
    ]
    all_paths = [ROOT / name for name in files] + case_paths
    freeze = {'experiment': 'low-alert-v2', 'selected_alpha': alpha,
              'thresholds': {'new_model': cutoff,
                             'old_model': read_json(ROOT / 'experiments/light_model_study/freeze.json')['thresholds']['model'],
                             'fusion': read_json(ROOT / 'experiments/light_model_study/freeze.json')['thresholds']['fusion']},
              'hashes_sha256': {str(path.relative_to(ROOT)): base.sha(path) for path in all_paths},
              'test_sources': [item['id'] for item in holdout['files']],
              'test_source_sha256': sorted(test_hashes)}
    write_json(outputs[2], freeze)
    print('MODEL_FROZEN train_sources=', len(sources['train']), 'validation_sources=',
          len(sources['validation']), 'alpha=', alpha, 'threshold=', cutoff, flush=True)


if __name__ == '__main__':
    main()
