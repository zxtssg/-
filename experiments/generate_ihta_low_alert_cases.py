"""Create held-out IHTApark cases only after the development freeze."""
from __future__ import annotations
import json
from math import gcd
from pathlib import Path
import numpy as np
from scipy import signal
from scipy.io import wavfile
import generate_light_cases as original
from evaluate_real_stereo import RATE, make_wav
from evaluate_satp_expanded import add_target
import stereo_locator
import stereo_locator_v2
from train_low_alert_ranker import DATA, ROOT, ART, read_json

DEST = DATA / 'light_model_cases/new_holdout_v2'


def check_freeze():
    freeze = read_json(ART / 'freeze.json')
    if freeze.get('experiment') != 'low-alert-v2':
        raise ValueError('Incorrect freeze file')
    for name, expected in freeze['hashes_sha256'].items():
        if original.sha(ROOT / name) != expected:
            raise ValueError('Frozen file changed: ' + name)
    manifest = read_json(DATA / 'ihtapark/manifest.json')
    if (sorted(x['sha256'] for x in manifest['files']) != freeze['test_source_sha256'] or
            [x['id'] for x in manifest['files']] != freeze['test_sources']):
        raise ValueError('Held-out manifest changed')
    return freeze, manifest


def audio_from_file(path):
    rate, samples = wavfile.read(path)
    if samples.ndim != 2 or samples.shape[1] != 2:
        raise ValueError(f'Expected stereo WAV: {path.name} {samples.shape}')
    if np.issubdtype(samples.dtype, np.signedinteger):
        x = samples.astype(np.float64) / float(1 << (np.iinfo(samples.dtype).bits - 1))
    elif np.issubdtype(samples.dtype, np.floating):
        x = samples.astype(np.float64)
    else:
        raise ValueError('Unsupported WAV data type: ' + str(samples.dtype))
    if not np.isfinite(x).all() or rate <= 0:
        raise ValueError('Invalid audio samples or sample rate')
    d = gcd(int(rate), RATE)
    return signal.resample_poly(x, RATE // d, int(rate) // d, axis=0)


def main():
    _, manifest = check_freeze()
    DEST.mkdir(parents=True, exist_ok=True)
    for item in manifest['files']:
        path = DATA / 'ihtapark' / item['file']
        if original.sha(path) != item['sha256']:
            raise ValueError('Held-out source hash mismatch: ' + str(path))
        source = 'ihta_' + item['id']
        dest = DEST / (source + '.json')
        if dest.exists():
            cached = read_json(dest)
            if (cached.get('source_sha256') == item['sha256'] and
                    cached.get('generator_sha256') == original.sha(Path(__file__)) and
                    cached.get('freeze_sha256') == original.sha(ART / 'freeze.json') and
                    cached.get('extractor_hashes') == original.extractor_hashes() and
                    len(cached.get('cases', [])) == 36):
                print('CACHED', source, flush=True)
                continue
            raise FileExistsError('Mismatched existing held-out cache: ' + str(dest))
        samples = audio_from_file(path)
        rows = []
        for offset in (0, 9, 18):
            background = samples[offset * RATE:(offset + 8) * RATE]
            if len(background) != 8 * RATE:
                raise ValueError('Recording is shorter than 26 seconds: ' + str(path))
            for kind in ('natural', 'weak', 'medium', 'strong'):
                if kind == 'natural':
                    x, truth = background.copy(), None
                else:
                    x, truth = add_target(background, source, offset, kind)
                for gain in ('none', 'left_055', 'right_055'):
                    affected = x.copy()
                    if gain == 'left_055':
                        affected[:, 0] *= .55
                    if gain == 'right_055':
                        affected[:, 1] *= .55
                    raw = make_wav(affected)
                    rows.append({'source': source, 'offset_s': offset, 'kind': kind,
                                 'condition': gain, 'truth': truth,
                                 'original': stereo_locator.locate(raw)['candidates'],
                                 'adjusted': stereo_locator_v2.locate(raw)['candidates']})
        value = {'generator_version': 'ihta-low-alert-v2', 'source': source,
                 'source_sha256': item['sha256'], 'split': 'new_holdout_v2',
                 'generator_sha256': original.sha(Path(__file__)),
                 'freeze_sha256': original.sha(ART / 'freeze.json'),
                 'extractor_hashes': original.extractor_hashes(), 'cases': rows}
        dest.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
        print('GENERATED', source, 'cases=', len(rows), flush=True)
    print('HOLDOUT_CASES_COMPLETE sources=', len(manifest['files']), flush=True)


if __name__ == '__main__':
    main()
