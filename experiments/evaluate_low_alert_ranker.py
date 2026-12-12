"""Evaluate the frozen low-alert experiment once on new held-out audio."""
from __future__ import annotations
import json
from pathlib import Path
import generate_light_cases as original
from generate_ihta_low_alert_cases import check_freeze, DEST
from train_low_alert_ranker import ART, ROOT, CONDITIONS, read_json, write_json
from train_light_ranker import evaluate


def acceptance(old, new, fusion):
    """Protocol-fixed rules, evaluated independently for each channel condition."""
    a = old['summary']; b = new['summary']; c = fusion['summary']
    old_denominators = [(a[k]['positive_cases'], a[k]['unmodified_background_cases']) for k in CONDITIONS]
    if (any(old_denominators[i] != (72, 24) for i in range(3)) or
            any((v[k]['positive_cases'], v[k]['unmodified_background_cases']) != (72, 24)
                for v in (b, c) for k in CONDITIONS)):
        raise ValueError('Unexpected final-test case counts')
    no_more = all(b[k]['background_alerts'] <= a[k]['background_alerts'] for k in CONDITIONS)
    any_fewer = any(b[k]['background_alerts'] < a[k]['background_alerts'] for k in CONDITIONS)
    no_large_hit_drop = all(b[k]['top3_hits'] >= a[k]['top3_hits'] - 3 for k in CONDITIONS)
    no_excess_fusion = all(b[k]['background_alerts'] / 24 <= c[k]['background_alerts'] / 24 + .05
                           for k in CONDITIONS)
    return {'no_more_background_alerts_than_old_in_each_condition': no_more,
            'fewer_alerts_than_old_in_at_least_one_condition': any_fewer,
            'hit_drop_at_most_three_per_condition': no_large_hit_drop,
            'background_rate_within_five_percentage_points_of_fusion': no_excess_fusion,
            'all_criteria_pass': no_more and any_fewer and no_large_hit_drop and no_excess_fusion}


def levels(result):
    return {condition: {kind: {'cases': len(subset), 'hits': sum(x['hit'] for x in subset)}
                        for kind in ('weak', 'medium', 'strong')
                        for subset in [[x for x in result['cases']
                                        if x['condition'] == condition and x['kind'] == kind]]}
            for condition in CONDITIONS}


def main():
    output = ART / 'new_holdout_report.json'
    if output.exists():
        raise FileExistsError('First final-test report is preserved')
    freeze, manifest = check_freeze()
    old_model = read_json(ROOT / 'experiments/light_model_study/model.json')
    new_model = read_json(ART / 'model.json')
    rows = []
    cache_hashes = {}
    for item in manifest['files']:
        path = DEST / ('ihta_' + item['id'] + '.json')
        data = read_json(path)
        if (data['source_sha256'] != item['sha256'] or data['source'] != 'ihta_' + item['id'] or
                data['split'] != 'new_holdout_v2' or len(data['cases']) != 36 or
                data['generator_sha256'] != original.sha(ROOT / 'experiments/generate_ihta_low_alert_cases.py') or
                data['freeze_sha256'] != original.sha(ART / 'freeze.json') or
                data['extractor_hashes'] != original.extractor_hashes()):
            raise ValueError('Invalid test cache: ' + str(path))
        rows.extend(data['cases'])
        cache_hashes[path.name] = original.sha(path)
    old = evaluate(rows, 'model', freeze['thresholds']['old_model'], old_model)
    new = evaluate(rows, 'model', freeze['thresholds']['new_model'], new_model)
    fusion = evaluate(rows, 'fusion', freeze['thresholds']['fusion'])
    result = {'dataset': manifest['dataset'], 'dataset_doi': manifest['doi'],
              'dataset_source': manifest['source'], 'audio_sources': len(manifest['files']),
              'cases': len(rows), 'freeze_sha256': original.sha(ART / 'freeze.json'),
              'test_case_sha256': cache_hashes,
              'notes': ['Real background recordings, with synthetic target tones.',
                        'An alert on a background with no injected target is a trigger, not a verified false positive.',
                        'All eight recordings are from one park; clips and gain conditions are correlated.',
                        'Candidate ranking time excludes audio processing and feature extraction.'],
              'acceptance': acceptance(old, new, fusion),
              'levels': {'old_model': levels(old), 'new_model': levels(new), 'fusion': levels(fusion)},
              'methods': {'old_model': old, 'new_model': new, 'fusion': fusion}}
    write_json(output, result)
    print(json.dumps({'acceptance': result['acceptance'],
                      'summary': {k: v['summary'] for k, v in result['methods'].items()},
                      'levels': result['levels']}, ensure_ascii=False, indent=2), flush=True)
    print('FINAL_REPORT', output, flush=True)


if __name__ == '__main__':
    main()
