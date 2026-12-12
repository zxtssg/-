"""Evaluate the precommitted baseline-first hybrid on unseen recording sites."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))
import stereo_adaptive_hybrid as hybrid
import generate_adaptive_cases as cases
import train_adaptive_ranker as current
import train_light_ranker as prior
from evaluate_real_stereo import hit
from evaluate_adaptive_ranker import acceptance, levels

ART = ROOT/'experiments/adaptive_study'
DATA = ROOT/'experiments/datasets'
CONDITIONS = current.CONDITIONS


def check_hybrid_freeze():
    frozen = cases.read_json(ART/'hybrid_freeze.json')
    if frozen.get('experiment') != 'adaptive-hybrid-v1':
        raise ValueError('Unexpected hybrid freeze')
    cases.check_freeze()
    for name, expected in frozen['hashes_sha256'].items():
        if cases.sha(ROOT/name) != expected:
            raise ValueError('Hybrid frozen input changed: '+name)
    return frozen


def combine_results(baseline, expanded):
    if len(baseline['cases']) != len(expanded['cases']):
        raise ValueError('Unpaired case counts')
    details = []
    for old, new in zip(baseline['cases'], expanded['cases']):
        if any(old[k] != new[k] for k in ('source', 'offset_s', 'condition', 'kind', 'truth')):
            raise ValueError('Unpaired cases')
        chosen = hybrid.merge(old['candidates'], new['candidates'])
        truth = old['truth']
        details.append({'source': old['source'], 'offset_s': old['offset_s'], 'condition': old['condition'],
                        'kind': old['kind'], 'truth': truth,
                        'hit': bool(truth and any(hit(c, truth) for c in chosen)),
                        'pool_oracle': bool(truth and (old['pool_oracle'] or new['pool_oracle'])),
                        'alert': bool(chosen), 'candidates': chosen})
    summary = {}
    for condition in CONDITIONS:
        positives = [x for x in details if x['condition'] == condition and x['truth'] is not None]
        negatives = [x for x in details if x['condition'] == condition and x['truth'] is None]
        summary[condition] = {'positive_cases': len(positives), 'top3_hits': sum(x['hit'] for x in positives),
                              'pool_oracle_hits': sum(x['pool_oracle'] for x in positives),
                              'unmodified_background_cases': len(negatives),
                              'background_alerts': sum(x['alert'] for x in negatives)}
    return {'summary': summary, 'cases': details}


def main():
    output = ART/'hybrid_holdout_report.json'
    if output.exists():
        raise FileExistsError('Preserving first hybrid holdout report')
    check_hybrid_freeze()
    freeze = cases.check_freeze()
    manifest = cases.read_json(DATA/'urban_world_adaptive_test/manifest.json')
    freeze_sha = cases.sha(ART/'freeze.json')
    rows, cache_hashes, exclusions = [], {}, []
    for item in manifest['files']:
        source = 'world_'+item['id']
        cache = cases.CASES/'holdout'/(source+'.json')
        value = cases.read_json(cache)
        if (value['version'] != cases.VERSION or value['source'] != source or value['split'] != 'holdout' or
                value['source_sha256'] != item['sha256'] or value['extractor_hashes'] != cases.extractor_hashes() or
                value['freeze_sha256'] != freeze_sha or
                len(value['cases']) != 12*(3-len(value['excluded_clips']))):
            raise ValueError('Mismatched held-out cases: '+str(cache))
        rows.extend(value['cases']); cache_hashes[cache.name] = cases.sha(cache)
        exclusions.extend([{'source': source, **x} for x in value['excluded_clips']])
    old_model = cases.read_json(ROOT/'experiments/snr_study/model.json')
    new_model = cases.read_json(ART/'model.json')
    baseline = prior.evaluate(rows, 'model', freeze['baseline_threshold'], old_model)
    expanded = current.evaluate(rows, new_model, freeze['threshold'])
    combined = combine_results(baseline, expanded)
    result = {'dataset': manifest['dataset'], 'source': manifest['source'], 'doi': manifest['doi'],
              'recordings': len(manifest['files']), 'cities': sorted({x['city'] for x in manifest['files']}),
              'cases': len(rows), 'excluded_clips': exclusions,
              'hybrid_freeze_sha256': cases.sha(ART/'hybrid_freeze.json'), 'case_hashes_sha256': cache_hashes,
              'acceptance': acceptance(baseline, combined),
              'by_level': {'baseline': levels(baseline), 'adaptive_only': levels(expanded),
                           'hybrid': levels(combined)},
              'notes': ['Previous baseline is preserved first; added candidates come from the adaptive model.',
                        'Models use separate ranking scores; score values are not compared across models.',
                        'New recordings and locations, but same cities, dataset and recording setup as development.',
                        'Synthetic tones over real backgrounds; background triggers are not verified false positives.',
                        'Cases from the same recording or city are correlated.'],
              'methods': {'baseline': baseline, 'adaptive_only': expanded, 'hybrid': combined}}
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    print(json.dumps({'recordings': result['recordings'], 'cases': result['cases'], 'excluded_clips': exclusions,
                      'acceptance': result['acceptance'],
                      'summary': {k: v['summary'] for k,v in result['methods'].items()},
                      'by_level': result['by_level']}, ensure_ascii=False, indent=2), flush=True)
    print('HYBRID_HOLDOUT_REPORT', output, flush=True)


if __name__ == '__main__':
    main()
