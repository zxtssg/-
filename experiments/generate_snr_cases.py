"""Generate source-grouped, PCM-verified SNR examples without touching old caches."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
import stereo_locator
import stereo_locator_v2
from generate_ihta_low_alert_cases import audio_from_file
from train_low_alert_ranker import SOUNDSCAPE_VALIDATION
import snr_target

DATA = ROOT / 'experiments/datasets'
CASES = DATA / 'snr_cases_v3'
ART = ROOT / 'experiments/snr_study'
VERSION = 'snr-cases-v3'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf8'))


def extractor_hashes():
    names = ['backend/stereo_locator.py', 'backend/stereo_locator_v2.py',
             'experiments/snr_target.py', 'experiments/generate_snr_cases.py',
             'experiments/generate_ihta_low_alert_cases.py']
    return {name: sha(ROOT / name) for name in names}


def sources(split):
    if split == 'holdout':
        manifest = read_json(DATA / 'urban_world/manifest.json')
        return [('world_' + x['id'], DATA / 'urban_world' / x['file'], x['sha256'])
                for x in manifest['files']]
    if split not in ('train', 'validation'):
        raise ValueError('Unknown split')
    result = []
    satp = read_json(DATA / 'satp/manifest_complete.json')
    for x in satp['files']:
        if x['split'] == split:
            result.append(('satp_' + Path(x['file']).stem, DATA / 'satp' / x['file'], x['sha256']))
    soundscape = read_json(DATA / 'soundscape2026/manifest.json')
    for x in soundscape['files']:
        group = 'validation' if x['id'] in SOUNDSCAPE_VALIDATION else 'train'
        if group == split:
            result.append(('external_' + x['id'], DATA / 'soundscape2026' / x['file'], x['sha256']))
    if split == 'train':
        ihta = read_json(DATA / 'ihtapark/manifest.json')
        for x in ihta['files']:
            result.append(('ihta_' + x['id'], DATA / 'ihtapark' / x['file'], x['sha256']))
    if len(result) != {'train': 40, 'validation': 5}[split]:
        raise ValueError('Unexpected development source count')
    return result


def check_freeze():
    path = ART / 'freeze.json'
    if not path.exists():
        raise ValueError('Holdout requires a frozen development model')
    freeze = read_json(path)
    if freeze.get('experiment') != 'snr-study-v3':
        raise ValueError('Unexpected holdout freeze')
    for name, expected in freeze['hashes_sha256'].items():
        if sha(ROOT / name) != expected:
            raise ValueError('Frozen input changed: ' + name)
    manifest = read_json(DATA / 'urban_world/manifest.json')
    if [x['sha256'] for x in manifest['files']] != freeze['holdout_source_sha256']:
        raise ValueError('Holdout source list changed')
    return freeze


def generate_one(source_id, path, expected, split):
    if sha(path) != expected:
        raise ValueError('Source hash mismatch: ' + str(path))
    dest = CASES / split / (source_id + '.json')
    hashes = extractor_hashes()
    if dest.exists():
        old = read_json(dest)
        if (old.get('version') == VERSION and old.get('source') == source_id and
                old.get('split') == split and old.get('source_sha256') == expected and
                old.get('extractor_hashes') == hashes):
            print('CACHED', split, source_id, 'cases=', len(old['cases']), flush=True)
            return
        raise FileExistsError('Refusing to replace mismatched case cache: ' + str(dest))
    samples = audio_from_file(path)
    rows = []
    excluded = []
    for offset in (0, 9, 18):
        bg = samples[offset * snr_target.RATE:(offset + 8) * snr_target.RATE]
        if len(bg) != 8 * snr_target.RATE:
            raise ValueError('Audio shorter than 26 seconds: ' + str(path))
        try:
            examples = snr_target.build_examples(bg, source_id, offset)
        except snr_target.CalibrationError as error:
            excluded.append({'offset_s': offset, 'reason': str(error)})
            continue
        for item in examples:
            raw = item['raw']
            rows.append({'source': source_id, 'offset_s': offset, 'kind': item['kind'],
                         'condition': item['condition'], 'truth': item['truth'],
                         'shared_peak_scale': item['shared_peak_scale'],
                         'original': stereo_locator.locate(raw)['candidates'],
                         'adjusted': stereo_locator_v2.locate(raw)['candidates']})
    dest.parent.mkdir(parents=True, exist_ok=True)
    value = {'version': VERSION, 'source': source_id, 'split': split,
             'source_sha256': expected, 'extractor_hashes': hashes,
             'excluded_clips': excluded, 'cases': rows}
    temporary = dest.with_suffix('.json.part')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    temporary.replace(dest)
    print('GENERATED', split, source_id, 'cases=', len(rows), 'excluded=', len(excluded), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', required=True, choices=('train', 'validation', 'holdout'))
    args = parser.parse_args()
    if args.split == 'holdout':
        check_freeze()
    selected = sources(args.split)
    if not selected:
        raise ValueError('No sources selected')
    for item in selected:
        generate_one(*item, args.split)
    print('SNR_CASES_COMPLETE', args.split, 'sources=', len(selected), flush=True)


if __name__ == '__main__':
    main()
