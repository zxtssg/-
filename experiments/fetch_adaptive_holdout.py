"""Download only preselected, previously unused binaural ZIP members."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
import hashlib
import json
import struct
import time
import fetch_urban_world_subset as original

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'experiments/datasets/urban_world_adaptive_test'
SELECTION = ROOT / 'experiments/adaptive_holdout_selection.json'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def central_index():
    end = original.SIZE - 1
    start = original.SIZE - 65536
    request = Request(original.URL, headers={'Range': f'bytes={start}-{end}',
                                            'User-Agent': 'other-clue-course/1.0'})
    for attempt in range(10):
        try:
            with urlopen(request, timeout=90) as response:
                if (response.status != 206 or
                        response.headers.get('Content-Range') != f'bytes {start}-{end}/{original.SIZE}'):
                    raise OSError('Incorrect ZIP tail range')
                tail = response.read()
            if len(tail) != 65536:
                raise OSError('Incomplete ZIP tail')
            break
        except OSError as error:
            if attempt == 9:
                raise
            print('INDEX_RETRY', attempt + 1, type(error).__name__, flush=True)
            time.sleep(min(attempt + 1, 5))
    endpos = tail.rfind(b'PK\x05\x06')
    if endpos < 0:
        raise ValueError('ZIP end record not found')
    sig, disk, cd_disk, disk_count, count, length, offset, comment = struct.unpack_from('<4s4H2IH', tail, endpos)
    if sig != b'PK\x05\x06' or disk or cd_disk or disk_count != count or offset < start:
        raise ValueError('Unsupported ZIP central directory')
    position = offset - start
    finish = position + length
    if finish > endpos:
        raise ValueError('Invalid ZIP central directory range')
    index = {}
    for _ in range(count):
        values = struct.unpack_from('<4s6H3I5H2I', tail, position)
        if values[0] != b'PK\x01\x02' or values[4] != 8 or values[3] & 1:
            raise ValueError('Unexpected or encrypted ZIP entry')
        name_len, extra_len, comment_len = values[10:13]
        name = tail[position + 46:position + 46 + name_len].decode('utf8')
        index[name] = (values[16], values[8], format(values[7], '08x'), values[9])
        position += 46 + name_len + extra_len + comment_len
    if position != finish:
        raise ValueError('ZIP central directory length mismatch')
    return index, hashlib.sha256(tail[offset-start:finish]).hexdigest()


def main():
    selected = json.loads(SELECTION.read_text(encoding='utf8'))
    if (selected['metadata_sha256'] != sha(ROOT/'experiments/datasets/urban_world/upstream_metadata.json') or
            selected['previous_manifest_sha256'] != sha(ROOT/'experiments/datasets/urban_world/manifest.json')):
        raise ValueError('Holdout selection source metadata changed')
    index, directory_sha = central_index()
    choices = []
    reduced = {}
    for item in selected['files']:
        entry = index['binaural/' + item['upstream_name']]
        if entry[3] != 17280080:
            raise ValueError('Unexpected WAV length: ' + item['id'])
        reduced[item['id']] = entry[:3]
        choices.append((item['id'], item['city'], item['location'], item['upstream_name']))
    DEST.mkdir(parents=True, exist_ok=True)
    # Overrides apply only within this downloader process.
    original.DEST = DEST
    original.INDEX = reduced
    with ThreadPoolExecutor(max_workers=3) as pool:
        records = list(pool.map(original.fetch, choices))
    expected_ids = [x['id'] for x in selected['files']]
    if [x['id'] for x in records] != expected_ids:
        raise ValueError('Unexpected downloaded source ordering')
    manifest = {'dataset': 'Urban Soundscapes of the World', 'doi': '10.5281/zenodo.10106181',
                'source': selected['source'], 'license': 'CC-BY-4.0',
                'authors': ['Bert De Coensel', 'Dick Botteldooren', 'Sun Kang', 'Timothy Van Renterghem'],
                'selection_sha256': sha(SELECTION), 'central_directory_sha256': directory_sha,
                'selection_rule': selected['selection_rule'], 'limitation': selected['limitation'],
                'checksum_note': 'Individual uncompressed WAV verified against ZIP member CRC32; whole ZIP not downloaded.',
                'files': records}
    output = DEST / 'manifest.json'
    if output.exists() and json.loads(output.read_text(encoding='utf8')) != manifest:
        raise FileExistsError('Existing manifest differs; preserving it')
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print('NEW_SITES_VERIFIED recordings=', len(records), 'cities=', len({x['city'] for x in records}), flush=True)


if __name__ == '__main__':
    main()
