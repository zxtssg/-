"""First external comparison on frozen, PCM-calibrated synthetic targets."""
from pathlib import Path
import json
import generate_snr_cases as gen
import snr_target
from train_light_ranker import evaluate

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / 'experiments/snr_study'
DATA = ROOT / 'experiments/datasets'
CONDITIONS = snr_target.CONDITIONS


def checks(previous, new, fusion):
    a, b, c = previous['summary'], new['summary'], fusion['summary']
    for condition in CONDITIONS:
        for result in (a, b, c):
            if result[condition]['positive_cases'] <= 0 or result[condition]['unmodified_background_cases'] <= 0:
                raise ValueError('A condition has no usable positive or background cases')
        if any((result[condition]['positive_cases'], result[condition]['unmodified_background_cases']) !=
               (a[condition]['positive_cases'], a[condition]['unmodified_background_cases']) for result in (b, c)):
            raise ValueError('The compared methods have different inputs')
    within_hit_loss = all(b[k]['top3_hits'] / b[k]['positive_cases'] >=
                          a[k]['top3_hits'] / a[k]['positive_cases'] - .03 for k in CONDITIONS)
    no_more_alerts = all(b[k]['background_alerts'] <= a[k]['background_alerts'] for k in CONDITIONS)
    fewer_alerts = any(b[k]['background_alerts'] < a[k]['background_alerts'] for k in CONDITIONS)
    fusion_limit = all(b[k]['background_alerts'] / b[k]['unmodified_background_cases'] <=
                       c[k]['background_alerts'] / c[k]['unmodified_background_cases'] + .05
                       for k in CONDITIONS)
    return {'hit_rate_drop_at_most_3pp_each_condition': within_hit_loss,
            'no_more_alerts_than_previous_in_any_condition': no_more_alerts,
            'fewer_alerts_than_previous_in_at_least_one_condition': fewer_alerts,
            'background_trigger_rate_within_5pp_of_fusion': fusion_limit,
            'all_criteria_pass': within_hit_loss and no_more_alerts and fewer_alerts and fusion_limit}


def by_level(result):
    return {condition: {level: {'cases': len(subset), 'hits': sum(x['hit'] for x in subset)}
                        for level in snr_target.LEVEL_DB
                        for subset in [[x for x in result['cases']
                                        if x['condition'] == condition and x['kind'] == level]]}
            for condition in CONDITIONS}


def main():
    output = ART / 'holdout_report.json'
    if output.exists():
        raise FileExistsError('Preserving the first holdout evaluation')
    freeze = gen.check_freeze()
    manifest = gen.read_json(DATA / 'urban_world/manifest.json')
    rows, exclusions, case_hashes = [], [], {}
    for item in manifest['files']:
        source = 'world_' + item['id']
        cache = gen.CASES / 'holdout' / (source + '.json')
        value = gen.read_json(cache)
        if (value['version'] != gen.VERSION or value['source'] != source or
                value['split'] != 'holdout' or value['source_sha256'] != item['sha256'] or
                value['extractor_hashes'] != gen.extractor_hashes() or
                len(value['cases']) != 12 * (3 - len(value['excluded_clips']))):
            raise ValueError('Invalid held-out cache: ' + str(cache))
        rows.extend(value['cases'])
        exclusions.extend([{'source': source, **entry} for entry in value['excluded_clips']])
        case_hashes[cache.name] = gen.sha(cache)
    if len(rows) % 12:
        raise ValueError('Incomplete paired test cases')
    measurements = {level: [r['truth']['pcm16_snr_db'] for r in rows if r['kind'] == level]
                    for level in snr_target.LEVEL_DB}
    for level, values in measurements.items():
        if not values or any(abs(v - snr_target.LEVEL_DB[level]) > snr_target.MAX_ENCODING_ERROR_DB
                             for v in values):
            raise ValueError('Holdout SNR calibration mismatch')
    models = {'old_model': gen.read_json(ROOT / 'experiments/light_model_study/model.json'),
              'low_alert_model': gen.read_json(ROOT / 'experiments/low_alert_study/model.json'),
              'new_model': gen.read_json(ART / 'model.json')}
    methods = {name: evaluate(rows, 'model', freeze['thresholds'][name], model)
               for name, model in models.items()}
    methods['fusion'] = evaluate(rows, 'fusion', freeze['thresholds']['fusion'])
    report = {'dataset': manifest['dataset'], 'source': manifest['source'], 'doi': manifest['doi'],
              'sources': len(manifest['files']), 'cities': sorted({x['city'] for x in manifest['files']}),
              'cases': len(rows), 'excluded_clips': exclusions,
              'freeze_sha256': gen.sha(ART / 'freeze.json'), 'case_sha256': case_hashes,
              'calibration': {level: {'target_db': snr_target.LEVEL_DB[level], 'count': len(values),
                                      'min_pcm16_db': min(values), 'max_pcm16_db': max(values)}
                              for level, values in measurements.items()},
              'acceptance': checks(methods['low_alert_model'], methods['new_model'], methods['fusion']),
              'by_level': {name: by_level(result) for name, result in methods.items()},
              'notes': ['Real binaural backgrounds with synthetic narrow-band targets, not real-clue labels.',
                        'Unmodified-background triggers are not validated real-world false positives.',
                        'Audio clips, target levels, and channel conditions are correlated.',
                        'Peak-normalization changes absolute level but preserves relative gains and SNR.'],
              'methods': methods}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(json.dumps({'sources': report['sources'], 'cities': report['cities'], 'cases': report['cases'],
                      'excluded_clips': report['excluded_clips'], 'calibration': report['calibration'],
                      'acceptance': report['acceptance'],
                      'summary': {name: result['summary'] for name, result in methods.items()},
                      'by_level': report['by_level']}, ensure_ascii=False, indent=2), flush=True)
    print('SNR_HOLDOUT_REPORT', output, flush=True)


if __name__ == '__main__':
    main()
