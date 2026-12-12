"""Train an expanded-pool ranker on development data and freeze before test."""
from pathlib import Path
import json
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))
import stereo_locator_adaptive as detector
import stereo_adaptive_ranker as ranker
import generate_adaptive_cases as cases
import train_light_ranker as prior
from evaluate_real_stereo import hit

ART = ROOT/'experiments/adaptive_study'
DATA = ROOT/'experiments/datasets'
CONDITIONS = ('none', 'left_055', 'right_055')


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


def candidate_pool(row):
    return detector.pool(row['adaptive_original'], row['adaptive_adjusted'], max_candidates=48)


def load_split(split):
    rows, names, hashes, paths, exclusions = [], [], set(), [], []
    for source, _, expected, old_split in cases.sources(split):
        path = cases.CASES/split/(source+'.json')
        value = cases.read_json(path)
        if (value['version'] != cases.VERSION or value['source'] != source or value['split'] != split or
                value['source_sha256'] != expected or value['extractor_hashes'] != cases.extractor_hashes() or
                len(value['cases']) != 12*(3-len(value['excluded_clips']))):
            raise ValueError('Mismatched development cache: '+str(path))
        if source in names or expected in hashes:
            raise ValueError('Duplicate development recording')
        if old_split is not None:
            old = DATA/'snr_cases_v3'/old_split/(source+'.json')
            if cases.sha(old) != value['baseline_cache_sha256']:
                raise ValueError('Previous development cache changed')
        names.append(source); hashes.add(expected); paths.append(path); rows.extend(value['cases'])
        exclusions.extend([{'source': source, **x} for x in value['excluded_clips']])
    if not rows:
        raise ValueError('No valid cases')
    return rows, names, hashes, paths, exclusions


def arrays(rows):
    x, y = [], []
    for row in rows:
        for candidate in candidate_pool(row):
            x.append(ranker.features(candidate))
            y.append(int(row['truth'] is not None and hit(candidate, row['truth'])))
    if not x or len(set(y)) != 2:
        raise ValueError('Training needs positive and negative candidates')
    return np.stack(x), np.asarray(y, dtype=np.float64)


def fit(x, y, alpha):
    model = prior.fit(x, y, alpha)
    model['version'] = ranker.VERSION
    model['features'] = list(ranker.FEATURES)
    model['model_type'] = 'class-balanced L2 logistic regression'
    return model


def score_max(row, model):
    candidates = ranker.rank(candidate_pool(row), model)
    return max((x['model_score'] for x in candidates), default=0.)


def threshold(rows, model):
    values = sorted(score_max(row, model) for row in rows if row['truth'] is None)
    if not values:
        raise ValueError('No background examples for validation')
    return values[int(np.ceil(.95*len(values)))-1]


def evaluate(rows, model, cutoff):
    details = []
    for row in rows:
        possible = candidate_pool(row)
        selected = [x for x in ranker.rank(possible, model) if x['model_score'] > cutoff]
        truth = row['truth']
        details.append({'source': row['source'], 'offset_s': row['offset_s'], 'condition': row['condition'],
                        'kind': row['kind'], 'truth': truth,
                        'hit': bool(truth and any(hit(c, truth) for c in selected)),
                        'pool_oracle': bool(truth and any(hit(c, truth) for c in possible)),
                        'alert': bool(selected), 'candidate_pool_size': len(possible), 'candidates': selected})
    summary = {}
    for condition in CONDITIONS:
        p = [x for x in details if x['condition'] == condition and x['truth'] is not None]
        n = [x for x in details if x['condition'] == condition and x['truth'] is None]
        summary[condition] = {'positive_cases': len(p), 'top3_hits': sum(x['hit'] for x in p),
                              'pool_oracle_hits': sum(x['pool_oracle'] for x in p),
                              'unmodified_background_cases': len(n), 'background_alerts': sum(x['alert'] for x in n)}
    return {'threshold': float(cutoff), 'summary': summary, 'cases': details}


def main():
    ART.mkdir(parents=True, exist_ok=True)
    outputs = [ART/'model.json', ART/'validation_report.json', ART/'freeze.json']
    if any(x.exists() for x in outputs):
        raise FileExistsError('Preserving existing adaptive model artifacts')
    train, train_names, train_hash, train_paths, train_excl = load_split('train')
    val, val_names, val_hash, val_paths, val_excl = load_split('validation')
    manifest = cases.read_json(DATA/'urban_world_adaptive_test/manifest.json')
    selection_path = ROOT/'experiments/adaptive_holdout_selection.json'
    selected = cases.read_json(selection_path)
    if (manifest['selection_sha256'] != cases.sha(selection_path) or
            [x['id'] for x in manifest['files']] != [x['id'] for x in selected['files']] or
            len({x['city'] for x in manifest['files']}) != 9):
        raise ValueError('Held-out sites do not match metadata-only preselection')
    holdout_hash = [x['sha256'] for x in manifest['files']]
    if (len(train_names) != 40 or len(val_names) != 23 or len(holdout_hash) != 18 or
            train_hash & val_hash or len(set(holdout_hash)) != 18 or
            set(holdout_hash) & (train_hash | val_hash)):
        raise ValueError('Invalid source groups or source leakage')
    x, y = arrays(train)
    trials = []
    for alpha in prior.REGULARIZATION:
        model = fit(x, y, alpha)
        cutoff = threshold(val, model)
        result = evaluate(val, model, cutoff)
        weak = sum(v['hit'] for v in result['cases'] if v['kind'] == 'weak')
        all_hits = sum(v['top3_hits'] for v in result['summary'].values())
        alerts = sum(v['background_alerts'] for v in result['summary'].values())
        trials.append((weak, all_hits, -alerts, alpha, model, cutoff))
        print('ADAPTIVE_DEV_TRIAL alpha=', alpha, 'weak_hits=', weak, 'all_hits=', all_hits,
              'alerts=', alerts, 'threshold=', cutoff, flush=True)
    weak, all_hits, neg_alerts, alpha, model, cutoff = max(trials, key=lambda z: z[:4])
    model.update({'experiment_variant': 'adaptive-pool-v1', 'profile': 'sensitive',
                  'per_variant_limit': 24, 'pool_limit': 48, 'threshold': cutoff,
                  'selection': 'development weak hits, all hits, fewer alerts, larger L2',
                  'threshold_selection': 'validation background max score, nearest-rank 95th percentile; strict >',
                  'training_sources': train_names, 'validation_sources': val_names,
                  'training_candidate_count': len(y), 'training_positive_candidates': int(y.sum())})
    report = {'training_sources': train_names, 'validation_sources': val_names,
              'training_cases': len(train), 'validation_cases': len(val),
              'training_excluded_clips': train_excl, 'validation_excluded_clips': val_excl,
              'candidate_count': len(y), 'positive_candidate_count': int(y.sum()),
              'selected_alpha': alpha, 'threshold': cutoff,
              'trials': [{'alpha': a, 'weak_hits': w, 'all_hits': h, 'alerts': -n, 'threshold': t}
                         for w, h, n, a, _, t in trials],
              'new_model': evaluate(val, model, cutoff)}
    write_json(outputs[0], model)
    write_json(outputs[1], report)
    files = ['backend/stereo_locator.py', 'backend/stereo_locator_v2.py', 'backend/stereo_locator_v2_fusion.py',
             'backend/stereo_light_ranker.py', 'backend/stereo_locator_snr_model.py', 'backend/stereo_snr_model.json',
             'backend/stereo_locator_adaptive.py', 'backend/stereo_adaptive_ranker.py',
             'experiments/evaluate_real_stereo.py', 'experiments/evaluate_satp_expanded.py',
             'experiments/generate_ihta_low_alert_cases.py', 'experiments/generate_light_cases.py',
             'experiments/train_light_ranker.py', 'experiments/train_low_alert_ranker.py',
             'experiments/snr_target.py', 'experiments/generate_snr_cases.py',
             'experiments/generate_adaptive_cases.py', 'experiments/train_adaptive_ranker.py',
             'experiments/evaluate_adaptive_ranker.py', 'experiments/ADAPTIVE_STUDY_PROTOCOL.md',
             'experiments/select_adaptive_holdout.py', 'experiments/fetch_adaptive_holdout.py',
             'experiments/diagnose_adaptive_candidates.py', 'experiments/diagnose_sensitive_candidates.py',
             'experiments/adaptive_holdout_selection.json',
             'experiments/adaptive_study/development_weak_pool_diagnostic.json',
             'experiments/adaptive_study/development_sensitive_diagnostic.json',
             'experiments/adaptive_study/development_sensitive_recheck.json',
             'experiments/snr_study/model.json', 'experiments/snr_study/freeze.json',
             'experiments/adaptive_study/model.json', 'experiments/adaptive_study/validation_report.json',
             'experiments/datasets/satp/manifest_complete.json',
             'experiments/datasets/soundscape2026/manifest.json',
             'experiments/datasets/ihtapark/manifest.json',
             'experiments/datasets/urban_world/manifest.json',
             'experiments/datasets/urban_world_adaptive_test/manifest.json']
    hashes = {name: cases.sha(ROOT/name) for name in files}
    for path in train_paths + val_paths:
        hashes[str(path.relative_to(ROOT))] = cases.sha(path)
    freeze = {'experiment': 'adaptive-pool-v1', 'holdout_sha256': holdout_hash,
              'selected_alpha': alpha, 'threshold': cutoff,
              'baseline_threshold': cases.read_json(ROOT/'experiments/snr_study/model.json')['threshold'],
              'hashes_sha256': hashes}
    write_json(outputs[2], freeze)
    print('ADAPTIVE_MODEL_FROZEN train_sources=', len(train_names), 'validation_sources=', len(val_names),
          'train_excluded=', len(train_excl), 'validation_excluded=', len(val_excl),
          'alpha=', alpha, 'threshold=', cutoff, flush=True)


if __name__ == '__main__':
    main()
