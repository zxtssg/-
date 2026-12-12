"""Development-only diagnosis on the 18 recordings inspected last time."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
import stereo_locator_adaptive as adaptive
from stereo_light_ranker import pool as old_pool
from evaluate_real_stereo import hit
from generate_ihta_low_alert_cases import audio_from_file
import snr_target

DATA = ROOT / 'experiments/datasets'
OUTPUT = ROOT / 'experiments/adaptive_study/development_weak_pool_diagnostic.json'


def main():
    if OUTPUT.exists():
        raise FileExistsError('Preserving existing development diagnostic')
    manifest = json.loads((DATA/'urban_world/manifest.json').read_text(encoding='utf8'))
    rows = []
    for item in manifest['files']:
        source = 'world_' + item['id']
        existing = json.loads((DATA/'snr_cases_v3/holdout'/(source+'.json')).read_text(encoding='utf8'))
        audio = audio_from_file(DATA/'urban_world'/item['file'])
        for offset in (0, 9, 18):
            background = audio[offset*snr_target.RATE:(offset+8)*snr_target.RATE]
            row = next(x for x in existing['cases']
                       if x['offset_s'] == offset and x['kind'] == 'weak' and x['condition'] == 'none')
            example = next(x for x in snr_target.build_examples(background, source, offset)
                           if x['kind'] == 'weak' and x['condition'] == 'none')
            if example['truth'] != row['truth']:
                raise ValueError('Development example does not match prior cached truth')
            result = {'source': source, 'offset_s': offset}
            result['old_pool'] = any(hit(c, row['truth']) for c in old_pool(row['original'], row['adjusted']))
            for profile in ('expanded', 'adaptive'):
                candidates = adaptive.candidate_lists(example['raw'], profile=profile)
                possible = adaptive.pool(candidates['original'], candidates['adjusted'])
                result[profile + '_pool'] = any(hit(c, row['truth']) for c in possible)
                result[profile + '_size'] = len(possible)
            rows.append(result)
        print('DEVELOPMENT_DIAGNOSED', source, flush=True)
    summary = {'cases': len(rows), **{name: sum(x[name] for x in rows)
                                      for name in ('old_pool', 'expanded_pool', 'adaptive_pool')}}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({'note': 'Previously examined recordings; development only, not new holdout.',
                                  'summary': summary, 'cases': rows}, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    print('DEVELOPMENT_WEAK_POOL', json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
