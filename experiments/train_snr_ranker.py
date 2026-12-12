"""Fit the ranker using calibrated development cases, then freeze inputs."""
from pathlib import Path
import argparse
import json
import train_light_ranker as base
import train_low_alert_ranker as low
import generate_snr_cases as cases
import snr_target

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'experiments/datasets'
ART = ROOT / 'experiments/snr_study'


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def load_split(split):
    rows = []
    sources = []
    hashes = set()
    paths = []
    exclusions = []
    for source, path, expected in cases.sources(split):
        cache = cases.CASES / split / (source + '.json')
        value = cases.read_json(cache)
        if (value['version'] != cases.VERSION or value['source'] != source or value['split'] != split or
                value['source_sha256'] != expected or value['extractor_hashes'] != cases.extractor_hashes()):
            raise ValueError('Invalid case cache: ' + str(cache))
        if source in sources or expected in hashes:
            raise ValueError('Duplicate development source')
        if len(value['cases']) != 12 * (3 - len(value['excluded_clips'])):
            raise ValueError('Unexpected case count: ' + str(cache))
        for row in value['cases']:
            truth = row['truth']
            if row['source'] != source or (truth is not None and
                    (row['kind'] not in snr_target.LEVEL_DB or
                     abs(truth['pcm16_snr_db'] - snr_target.LEVEL_DB[row['kind']]) > 1)):
                raise ValueError('Invalid calibrated row in ' + str(cache))
        sources.append(source)
        hashes.add(expected)
        paths.append(cache)
        rows.extend(value['cases'])
        exclusions.extend([{'source': source, **entry} for entry in value['excluded_clips']])
    if not rows:
        raise ValueError('No usable development cases')
    return rows, sources, hashes, paths, exclusions


def main():
    parser = argparse.ArgumentParser()
    stages = parser.add_mutually_exclusive_group()
    stages.add_argument('--train-only', action='store_true')
    stages.add_argument('--freeze-only', action='store_true')
    args = parser.parse_args()
    ART.mkdir(parents=True, exist_ok=True)
    output = [ART / 'model.json', ART / 'validation_report.json', ART / 'freeze.json']
    if args.freeze_only:
        if not all(p.is_file() for p in output[:2]) or output[2].exists():
            raise FileExistsError('Expected existing development artifacts and no freeze')
    elif any(p.exists() for p in output):
        raise FileExistsError('Preserving existing experiment outputs')
    train, train_sources, train_hash, train_paths, train_excl = load_split('train')
    val, val_sources, val_hash, val_paths, val_excl = load_split('validation')
    if train_hash & val_hash:
        raise ValueError('Identical source audio appears in training and validation')
    dev_paths = train_paths + val_paths + [DATA / 'satp/manifest_complete.json',
                                           DATA / 'soundscape2026/manifest.json',
                                           DATA / 'ihtapark/manifest.json']
    dev_hashes = {str(path.relative_to(ROOT)): cases.sha(path) for path in dev_paths}
    if args.freeze_only:
        model = cases.read_json(output[0])
        report = cases.read_json(output[1])
        if report['development_hashes_sha256'] != dev_hashes:
            raise ValueError('Development inputs changed since training')
        alpha = report['chosen_regularization']
        cutoff = report['chosen_threshold']
        if model['regularization'] != alpha or model['threshold'] != cutoff:
            raise ValueError('Model and development report disagree')
    else:
        x, y = base.arrays(train)
        trials = []
        for alpha in base.REGULARIZATION:
            model = base.fit(x, y, alpha)
            threshold = low.conservative_threshold(val, model)
            result = base.evaluate(val, 'model', threshold, model)
            hits = sum(v['top3_hits'] for v in result['summary'].values())
            alerts = sum(v['background_alerts'] for v in result['summary'].values())
            trials.append((hits, -alerts, alpha, model, threshold))
            print('SNR_DEVELOPMENT alpha=', alpha, 'hits=', hits, 'alerts=', alerts,
                  'threshold=', threshold, flush=True)
        hits, minus_alerts, alpha, model, cutoff = max(trials, key=lambda z: z[:3])
        model.update({'experiment_variant': 'snr-v3', 'threshold': cutoff,
                      'threshold_selection': 'validation negative max nearest-rank 95th percentile; strict >',
                      'selection': 'validation hits, then fewer alerts, then larger L2',
                      'training_sources': train_sources, 'validation_sources': val_sources,
                      'training_candidate_count': len(y), 'training_positive_candidates': int(y.sum())})
        report = {'training_sources': train_sources, 'validation_sources': val_sources,
                  'training_cases': len(train), 'validation_cases': len(val),
                  'training_excluded_clips': train_excl, 'validation_excluded_clips': val_excl,
                  'candidate_count': len(y), 'positive_candidate_count': int(y.sum()),
                  'chosen_regularization': alpha, 'chosen_threshold': cutoff,
                  'development_hashes_sha256': dev_hashes,
                  'trials': [{'alpha': a, 'hits': h, 'alerts': -n, 'threshold': t}
                             for h, n, a, _, t in trials],
                  'model': base.evaluate(val, 'model', cutoff, model)}
        write_json(output[0], model)
        write_json(output[1], report)
        print('SNR_MODEL_TRAINED train_sources=', len(train_sources), 'validation_sources=', len(val_sources),
              'excluded_train=', len(train_excl), 'excluded_validation=', len(val_excl),
              'alpha=', alpha, 'threshold=', cutoff, flush=True)
    if args.train_only:
        return
    holdout_path = DATA / 'urban_world/manifest.json'
    holdout = cases.read_json(holdout_path)
    if len(holdout['files']) != 18 or len({x['city'] for x in holdout['files']}) != 9:
        raise ValueError('Expected the preselected 18 recordings from nine cities')
    holdout_hash = [x['sha256'] for x in holdout['files']]
    if len(set(holdout_hash)) != len(holdout_hash) or set(holdout_hash) & (train_hash | val_hash):
        raise ValueError('Identical source audio appears in development and test')
    files = ['backend/stereo_locator.py', 'backend/stereo_locator_v2.py',
             'backend/stereo_locator_v2_fusion.py', 'backend/stereo_light_ranker.py',
             'experiments/evaluate_real_stereo.py', 'experiments/evaluate_satp_expanded.py',
             'experiments/generate_ihta_low_alert_cases.py', 'experiments/generate_light_cases.py',
             'experiments/train_light_ranker.py', 'experiments/train_low_alert_ranker.py',
             'experiments/snr_target.py', 'experiments/generate_snr_cases.py',
             'experiments/train_snr_ranker.py', 'experiments/evaluate_snr_ranker.py',
             'experiments/SNR_STUDY_PROTOCOL.md', 'experiments/snr_study/model.json',
             'experiments/snr_study/validation_report.json',
             'experiments/light_model_study/model.json', 'experiments/light_model_study/freeze.json',
             'experiments/low_alert_study/model.json', 'experiments/low_alert_study/freeze.json',
             'experiments/datasets/satp/manifest_complete.json',
             'experiments/datasets/soundscape2026/manifest.json',
             'experiments/datasets/ihtapark/manifest.json', 'experiments/datasets/urban_world/manifest.json']
    hashes = {name: cases.sha(ROOT / name) for name in files}
    for path in train_paths + val_paths:
        hashes[str(path.relative_to(ROOT))] = cases.sha(path)
    old_freeze = cases.read_json(ROOT / 'experiments/light_model_study/freeze.json')
    low_freeze = cases.read_json(ROOT / 'experiments/low_alert_study/freeze.json')
    freeze = {'experiment': 'snr-study-v3', 'selected_alpha': alpha,
              'thresholds': {'new_model': cutoff, 'low_alert_model': low_freeze['thresholds']['new_model'],
                             'old_model': old_freeze['thresholds']['model'],
                             'fusion': old_freeze['thresholds']['fusion']},
              'holdout_source_sha256': holdout_hash, 'hashes_sha256': hashes}
    write_json(output[2], freeze)
    print('SNR_MODEL_FROZEN train_sources=', len(train_sources), 'validation_sources=', len(val_sources),
          'excluded_train=', len(train_excl), 'excluded_validation=', len(val_excl),
          'alpha=', alpha, 'threshold=', cutoff, flush=True)


if __name__ == '__main__':
    main()
