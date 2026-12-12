"""Select 40 speaker-disjoint FLAC files from verified OpenSLR test-clean."""
import hashlib
import json
import tarfile
from pathlib import Path

root = Path('/home/ubuntu/cloudclue')
archive_path = root / 'experiments/phase2b/corpus/test-clean.tar.gz'
output = root / 'backend/case_data/phase2b'
expected_md5 = '32fa31d27d2e1cad72775fee3f4849a9'
md5 = hashlib.md5()  # Archive checksum supplied by OpenSLR, not used for security.
with archive_path.open('rb') as stream:
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        md5.update(chunk)
if md5.hexdigest() != expected_md5:
    raise SystemExit('OpenSLR archive MD5 mismatch')


def duration(data):
    if data[:4] != b'fLaC':
        raise ValueError('Not FLAC')
    size = int.from_bytes(data[5:8], 'big')
    if data[4] & 0x7f or size < 34:
        raise ValueError('Missing STREAMINFO')
    fields = int.from_bytes(data[18:26], 'big')
    rate = (fields >> 44) & ((1 << 20) - 1)
    samples = fields & ((1 << 36) - 1)
    return samples / rate, rate


candidates = {}
with tarfile.open(archive_path, mode='r|gz') as stream:
    for member in stream:
        parts = Path(member.name).parts
        if not member.isfile() or len(parts) != 5 or parts[:2] != ('LibriSpeech', 'test-clean') or not member.name.endswith('.flac'):
            continue
        speaker, chapter = parts[2], parts[3]
        if not speaker.isdigit() or not chapter.isdigit():
            continue
        data = stream.extractfile(member).read()
        seconds, rate = duration(data)
        if not 1 <= seconds <= 90:
            continue
        candidates.setdefault(speaker, []).append((seconds, rate, member.name, data))

if len(candidates) != 40:
    raise SystemExit(f'Expected 40 distinct speakers, found {len(candidates)}')
output.mkdir(parents=True, exist_ok=True)
catalog = []
for index, speaker in enumerate(sorted(candidates, key=int)):
    options = sorted(candidates[speaker], key=lambda item: item[0])
    selected = options[0] if index % 3 == 0 else options[len(options)//2] if index % 3 == 1 else options[-1]
    seconds, rate, original, data = selected
    audio_id = f'speech-p2b-{speaker}'
    destination = output / f'{audio_id}.flac'
    destination.write_bytes(data)
    catalog.append({'audio_id': audio_id, 'source_id': f'librispeech-speaker-{speaker}',
                    'original_path': original, 'duration_seconds': round(seconds, 3),
                    'sample_rate': rate, 'input_size_bytes': len(data),
                    'sha256': hashlib.sha256(data).hexdigest(),
                    'license': 'CC BY 4.0', 'source_url': 'https://www.openslr.org/12'})
(output / 'catalog.json').write_text(json.dumps(catalog, indent=2) + '\n')
print(json.dumps({'speakers': len(catalog), 'min_seconds': min(x['duration_seconds'] for x in catalog),
                  'max_seconds': max(x['duration_seconds'] for x in catalog),
                  'total_bytes': sum(x['input_size_bytes'] for x in catalog)}))
