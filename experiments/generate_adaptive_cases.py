"""Generate expanded-pool cases; untouched final sites require a model freeze."""
from pathlib import Path
import argparse
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))
import stereo_locator
import stereo_locator_v2
import stereo_locator_adaptive as adaptive
import generate_snr_cases as previous
from generate_ihta_low_alert_cases import audio_from_file
import snr_target

DATA = ROOT/'experiments/datasets'
CASES = DATA/'adaptive_cases_v1'
ART = ROOT/'experiments/adaptive_study'
VERSION = 'adaptive-cases-v1'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf8'))


def extractor_hashes():
    names = ['backend/stereo_locator.py', 'backend/stereo_locator_v2.py',
             'backend/stereo_locator_v2_fusion.py', 'backend/stereo_locator_adaptive.py',
             'experiments/snr_target.py', 'experiments/generate_ihta_low_alert_cases.py',
             'experiments/generate_snr_cases.py', 'experiments/generate_adaptive_cases.py']
    return {name: sha(ROOT/name) for name in names}


def sources(split):
    if split == 'train':
        return [(source, path, checksum, 'train') for source, path, checksum in previous.sources('train')]
    if split == 'validation':
        values = [(source, path, checksum, 'validation') for source, path, checksum in previous.sources('validation')]
        manifest = read_json(DATA/'urban_world/manifest.json')
        values.extend(('world_'+x['id'], DATA/'urban_world'/x['file'], x['sha256'], 'holdout')
                      for x in manifest['files'])
        return values
    if split == 'holdout':
        manifest = read_json(DATA/'urban_world_adaptive_test/manifest.json')
        return [('world_'+x['id'], DATA/'urban_world_adaptive_test'/x['file'], x['sha256'], None)
                for x in manifest['files']]
    raise ValueError('Unknown split')


def check_freeze():
    path = ART/'freeze.json'
    if not path.is_file():
        raise ValueError('Untouched test sites require a frozen model')
    freeze = read_json(path)
    if freeze.get('experiment') != 'adaptive-pool-v1':
        raise ValueError('Unexpected adaptive experiment freeze')
    for name, expected in freeze['hashes_sha256'].items():
        if sha(ROOT/name) != expected:
            raise ValueError('Frozen input changed: ' + name)
    manifest = read_json(DATA/'urban_world_adaptive_test/manifest.json')
    if [x['sha256'] for x in manifest['files']] != freeze['holdout_sha256']:
        raise ValueError('Held-out audio list changed')
    return freeze


def generate_one(source, path, expected, split, old_split):
    freeze_sha = None
    if split == 'holdout':
        check_freeze()
        freeze_sha = sha(ART/'freeze.json')
    if sha(path) != expected:
        raise ValueError('Source hash mismatch: ' + str(path))
    target = CASES/split/(source+'.json')
    hashes = extractor_hashes()
    baseline_hash = None
    baseline = None
    if old_split is not None:
        old_path = DATA/'snr_cases_v3'/old_split/(source+'.json')
        old_data = read_json(old_path)
        if (old_data['source_sha256'] != expected or old_data['extractor_hashes'] != previous.extractor_hashes() or
                old_data['source'] != source or old_data['split'] != old_split):
            raise ValueError('Prior case cache is mismatched: ' + str(old_path))
        baseline = {(row['offset_s'], row['condition'], row['kind']): row for row in old_data['cases']}
        baseline_hash = sha(old_path)
    if target.exists():
        value = read_json(target)
        if (value.get('version') == VERSION and value.get('source_sha256') == expected and
                value.get('source') == source and value.get('split') == split and
                value.get('extractor_hashes') == hashes and value.get('baseline_cache_sha256') == baseline_hash and
                value.get('freeze_sha256') == freeze_sha):
            print('CACHED_ADAPTIVE', split, source, 'cases=', len(value['cases']), flush=True)
            return
        raise FileExistsError('Existing adaptive cache does not match: ' + str(target))
    audio = audio_from_file(path)
    rows, exclusions = [], []
    for offset in (0, 9, 18):
        bg = audio[offset*snr_target.RATE:(offset+8)*snr_target.RATE]
        if len(bg) != 8*snr_target.RATE:
            raise ValueError('Source shorter than 26 seconds: '+str(path))
        try:
            examples = snr_target.build_examples(bg, source, offset)
        except snr_target.CalibrationError as error:
            exclusions.append({'offset_s': offset, 'reason': str(error)})
            continue
        for example in examples:
            raw = example['raw']
            if baseline is None:
                old_a = stereo_locator.locate(raw)['candidates']
                old_b = stereo_locator_v2.locate(raw)['candidates']
            else:
                old = baseline[(offset, example['condition'], example['kind'])]
                if old['truth'] != example['truth']:
                    raise ValueError('Prior case truth mismatch for '+source)
                old_a, old_b = old['original'], old['adjusted']
            generated = adaptive.candidate_lists(raw, profile='sensitive', limit=24)
            rows.append({'source': source, 'offset_s': offset, 'condition': example['condition'],
                         'kind': example['kind'], 'truth': example['truth'],
                         'original': old_a, 'adjusted': old_b,
                         'adaptive_original': generated['original'], 'adaptive_adjusted': generated['adjusted']})
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {'version': VERSION, 'source': source, 'split': split, 'source_sha256': expected,
               'extractor_hashes': hashes, 'baseline_cache_sha256': baseline_hash,
               'freeze_sha256': freeze_sha, 'excluded_clips': exclusions, 'cases': rows}
    temp = target.with_suffix('.json.part')
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    temp.replace(target)
    print('GENERATED_ADAPTIVE', split, source, 'cases=', len(rows), 'excluded=', len(exclusions), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', required=True, choices=('train', 'validation', 'holdout'))
    args = parser.parse_args()
    if args.split == 'holdout':
        check_freeze()
    selected = sources(args.split)
    if len(selected) != {'train': 40, 'validation': 23, 'holdout': 18}[args.split]:
        raise ValueError('Unexpected source count')
    for source, path, expected, old_split in selected:
        generate_one(source, path, expected, args.split, old_split)
    print('ADAPTIVE_CASES_COMPLETE', args.split, 'sources=', len(selected), flush=True)


if __name__ == '__main__':
    main()
