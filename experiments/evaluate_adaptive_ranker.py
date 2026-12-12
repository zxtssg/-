"""Frozen first comparison against the previous deployed experimental model."""
from pathlib import Path
import json
import generate_adaptive_cases as cases
import train_adaptive_ranker as current
import train_light_ranker as prior

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT/'experiments/adaptive_study'
DATA = ROOT/'experiments/datasets'
CONDITIONS = current.CONDITIONS


def levels(result):
    return {condition: {kind: {'cases': len(group), 'hits': sum(x['hit'] for x in group),
                               'pool_oracle_hits': sum(x['pool_oracle'] for x in group)}
                        for kind in ('weak', 'medium', 'strong')
                        for group in [[x for x in result['cases']
                                       if x['condition'] == condition and x['kind'] == kind]]}
            for condition in CONDITIONS}


def acceptance(old, new):
    a, b = old['summary'], new['summary']
    la, lb = levels(old), levels(new)
    for k in CONDITIONS:
        if (a[k]['positive_cases'] <= 0 or a[k]['unmodified_background_cases'] <= 0 or
                (a[k]['positive_cases'], a[k]['unmodified_background_cases']) !=
                (b[k]['positive_cases'], b[k]['unmodified_background_cases']) or
                la[k]['weak']['cases'] != lb[k]['weak']['cases']):
            raise ValueError('Missing or unpaired test cases')
    weak_no_loss = all(lb[k]['weak']['hits'] >= la[k]['weak']['hits'] for k in CONDITIONS)
    weak_gain = any(lb[k]['weak']['hits'] >= la[k]['weak']['hits']+3 for k in CONDITIONS)
    total_loss = all(b[k]['top3_hits']/b[k]['positive_cases'] >= a[k]['top3_hits']/a[k]['positive_cases']-.03
                     for k in CONDITIONS)
    background = all(b[k]['background_alerts']/b[k]['unmodified_background_cases'] <=
                     a[k]['background_alerts']/a[k]['unmodified_background_cases']+.05 for k in CONDITIONS)
    return {'weak_no_loss_in_any_condition': weak_no_loss, 'weak_gain_at_least_three_in_one': weak_gain,
            'overall_hit_rate_loss_at_most_3pp': total_loss,
            'background_rate_increase_at_most_5pp': background,
            'all_criteria_pass': weak_no_loss and weak_gain and total_loss and background}


def main():
    output = ART/'holdout_report.json'
    if output.exists():
        raise FileExistsError('Preserving first final test report')
    freeze = cases.check_freeze()
    manifest = cases.read_json(DATA/'urban_world_adaptive_test/manifest.json')
    rows, exclusions, cache_hashes = [], [], {}
    freeze_sha = cases.sha(ART/'freeze.json')
    for item in manifest['files']:
        source = 'world_'+item['id']
        cache = cases.CASES/'holdout'/(source+'.json')
        value = cases.read_json(cache)
        if (value['version'] != cases.VERSION or value['source'] != source or value['split'] != 'holdout' or
                value['source_sha256'] != item['sha256'] or value['extractor_hashes'] != cases.extractor_hashes() or
                value['freeze_sha256'] != freeze_sha or
                len(value['cases']) != 12*(3-len(value['excluded_clips']))):
            raise ValueError('Mismatched final test cache: '+str(cache))
        rows.extend(value['cases'])
        exclusions.extend([{'source': source, **x} for x in value['excluded_clips']])
        cache_hashes[cache.name] = cases.sha(cache)
    old_model = cases.read_json(ROOT/'experiments/snr_study/model.json')
    new_model = cases.read_json(ART/'model.json')
    baseline = prior.evaluate(rows, 'model', freeze['baseline_threshold'], old_model)
    updated = current.evaluate(rows, new_model, freeze['threshold'])
    report = {'dataset': manifest['dataset'], 'doi': manifest['doi'], 'source': manifest['source'],
              'recordings': len(manifest['files']), 'cities': sorted({x['city'] for x in manifest['files']}),
              'cases': len(rows), 'excluded_clips': exclusions, 'freeze_sha256': freeze_sha,
              'case_hashes_sha256': cache_hashes, 'acceptance': acceptance(baseline, updated),
              'by_level': {'baseline': levels(baseline), 'adaptive': levels(updated)},
              'notes': ['Audio and locations unused previously; cities, dataset and microphone setup overlap development.',
                        'Targets are synthetically injected narrow-band tones, not verified real clues.',
                        'An alert on an unmodified background is not a validated false positive.',
                        'Cases from one source or related cities are not independent.'],
              'methods': {'baseline': baseline, 'adaptive': updated}}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    print(json.dumps({'recordings': report['recordings'], 'cities': report['cities'], 'cases': report['cases'],
                      'excluded_clips': exclusions, 'acceptance': report['acceptance'],
                      'summary': {k: v['summary'] for k, v in report['methods'].items()},
                      'by_level': report['by_level']}, ensure_ascii=False, indent=2), flush=True)
    print('ADAPTIVE_HOLDOUT_REPORT', output, flush=True)


if __name__ == '__main__':
    main()
