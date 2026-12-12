"""Development-only sensitive-pool and unmodified-background diagnostic."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
import stereo_locator_adaptive as adaptive
from stereo_light_ranker import pool as old_pool, rank
from evaluate_real_stereo import hit
from generate_ihta_low_alert_cases import audio_from_file
import snr_target

DATA = ROOT / 'experiments/datasets'
OUTPUT = ROOT / 'experiments/adaptive_study/development_sensitive_diagnostic.json'


def main():
    if OUTPUT.exists():
        raise FileExistsError('Preserving existing development diagnostic')
    manifest = json.loads((DATA/'urban_world/manifest.json').read_text(encoding='utf8'))
    model = json.loads((ROOT/'experiments/snr_study/model.json').read_text(encoding='utf8'))
    threshold = model['threshold']
    rows = []
    for item in manifest['files']:
        source = 'world_' + item['id']
        existing = json.loads((DATA/'snr_cases_v3/holdout'/(source+'.json')).read_text(encoding='utf8'))
        audio = audio_from_file(DATA/'urban_world'/item['file'])
        for offset in (0, 9, 18):
            background = audio[offset*snr_target.RATE:(offset+8)*snr_target.RATE]
            examples = snr_target.build_examples(background, source, offset)
            for kind in ('natural', 'weak'):
                old = next(x for x in existing['cases']
                           if x['offset_s'] == offset and x['kind'] == kind and x['condition'] == 'none')
                example = next(x for x in examples if x['kind'] == kind and x['condition'] == 'none')
                if old['truth'] != example['truth']:
                    raise ValueError('Previously stored truth does not match')
                lists = adaptive.candidate_lists(example['raw'], profile='sensitive', limit=24)
                possible = adaptive.pool(lists['original'], lists['adjusted'], max_candidates=48)
                baseline = old_pool(old['original'], old['adjusted'])
                old_ranked = [x for x in rank(baseline, model) if x['model_score'] > threshold]
                new_ranked = [x for x in rank(possible, model) if x['model_score'] > threshold]
                truth = old['truth']
                rows.append({'source': source, 'offset_s': offset, 'kind': kind,
                             'old_pool_hit': bool(truth and any(hit(c, truth) for c in baseline)),
                             'new_pool_hit': bool(truth and any(hit(c, truth) for c in possible)),
                             'old_hit': bool(truth and any(hit(c, truth) for c in old_ranked)),
                             'new_hit': bool(truth and any(hit(c, truth) for c in new_ranked)),
                             'old_alert': bool(old_ranked), 'new_alert': bool(new_ranked),
                             'new_pool_size': len(possible)})
        print('SENSITIVE_DEV_DIAGNOSED', source, flush=True)
    weak = [r for r in rows if r['kind'] == 'weak']
    background = [r for r in rows if r['kind'] == 'natural']
    summary = {'weak_cases': len(weak), 'old_pool_hits': sum(r['old_pool_hit'] for r in weak),
               'sensitive_pool_hits': sum(r['new_pool_hit'] for r in weak),
               'old_model_hits': sum(r['old_hit'] for r in weak),
               'old_model_on_sensitive_pool_hits': sum(r['new_hit'] for r in weak),
               'background_cases': len(background), 'old_alerts': sum(r['old_alert'] for r in background),
               'old_model_on_sensitive_pool_alerts': sum(r['new_alert'] for r in background)}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({'note': 'Previously seen recordings, development diagnostic only.',
                                  'summary': summary, 'cases': rows}, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    print('SENSITIVE_DEVELOPMENT_DIAGNOSTIC', json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
