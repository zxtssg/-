"""Fetch a preselected multi-city binaural subset, validating ZIP member CRCs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import http.client
import json
import struct
import time
from urllib.request import Request, urlopen
import zlib

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'experiments/datasets/urban_world'
METADATA_MD5 = 'a55d55faa7aa5d46c5c49dc23105cd10'
URL = 'https://zenodo.org/api/records/10106181/files/binaural.zip/content'
SIZE = 2041438625
# Selected from metadata only, before processing the audio: two different
# locations in each of nine cities. These are 18 recordings, not 18 cities.
SELECTION = [
    ('R0050', 'Berlin', 'Breitscheidplatz'), ('R0052', 'Berlin', 'Tiergarten'),
    ('R0012', 'Boston', 'Boston Public Garden'), ('R0014', 'Boston', 'City Hall Plaza'),
    ('R0088', 'Chicago', 'Wrigley Building'), ('R0090', 'Chicago', 'Millennium Park - Cloud Gate'),
    ('R0035', 'Hong Kong', 'Golden Bauhinia Square'), ('R0037', 'Hong Kong', 'Johnston Road'),
    ('R0103', 'Madrid', 'Puerta del Sol'), ('R0105', 'Madrid', 'Plaza de San Miguel'),
    ('R0001', 'Montreal', 'Palais des congres'), ('R0003', 'Montreal', "Tour de l'horloge"),
    ('R0064', 'New York', 'City Hall'), ('R0066', 'New York', 'Zuccotti Park'),
    ('R0022', 'Tianjin', 'Peiyang Square (TJU campus)'), ('R0024', 'Tianjin', 'Youth Lake (TJU campus)'),
    ('R0119', 'Vilnius', 'Lukiskes Square'), ('R0121', 'Vilnius', 'Cathedral Square'),
]

# Obtained from the upstream ZIP central directory before any audio analysis:
# id -> (local-header offset, compressed byte count, uncompressed CRC32).
INDEX = {
    'R0050': (750441897, 15604348, '72128d03'), 'R0052': (779698584, 13383487, 'f88d1388'),
    'R0012': (166020428, 15434686, '2c1e89de'), 'R0014': (196700236, 15649677, 'd44ecb5a'),
    'R0088': (1338546886, 15879160, '152bc9cf'), 'R0090': (1370297647, 15870305, 'c717506e'),
    'R0035': (517280603, 15846323, '1d9111dc'), 'R0037': (549049170, 16169724, '5ad34d64'),
    'R0103': (1574584334, 15603181, '0aa9bea4'), 'R0105': (1604891234, 15436132, 'ab6b1090'),
    'R0001': (0, 15311796, 'f5a4eaec'), 'R0003': (30794337, 14821020, 'd5869b72'),
    'R0064': (959258693, 15934482, 'eccec0a0'), 'R0066': (991261681, 15845987, 'bde580f2'),
    'R0022': (320697428, 14774889, '93a03681'), 'R0024': (349995449, 14295115, '272049ae'),
    'R0119': (1816911916, 14891830, '0cb8a618'), 'R0121': (1846503040, 14993951, '5ae37df8'),
}


def fetch(selected):
    id, city, location, name = selected
    path = DEST / (id + '.wav')
    start, compressed_size, crc = INDEX[id]
    if path.is_file() and path.stat().st_size == 17280080 and format(zlib.crc32(path.read_bytes()), '08x') == crc:
        data = path.read_bytes()
        print('WORLD_CACHED', id, city, flush=True)
        return {'id': id, 'file': path.name, 'city': city, 'location': location,
                'upstream_name': name, 'bytes': len(data), 'zip_crc32': crc,
                'sha256': hashlib.sha256(data).hexdigest(), 'split': 'holdout'}
    if path.exists():
        raise FileExistsError('Preserving an existing non-matching source file: ' + str(path))
    # Fetch one member and 4096 bytes of header allowance in a single range;
    # repeated tiny range requests are unreliable on some proxy connections.
    end = start + 30 + 4096 + compressed_size - 1
    for attempt in range(8):
        try:
            request = Request(URL, headers={'Range': f'bytes={start}-{end}',
                                            'User-Agent': 'other-clue-course/1.0'})
            with urlopen(request, timeout=120) as response:
                if (response.status != 206 or
                        response.headers.get('Content-Range') != f'bytes {start}-{end}/{SIZE}'):
                    raise OSError('Server returned an incorrect byte range')
                raw = response.read()
            if len(raw) != end - start + 1:
                raise OSError('Incomplete byte range')
            header = struct.unpack_from('<IHHHHHIIIHH', raw)
            if header[0] != 0x04034b50 or header[3] != 8 or header[2] & 1:
                raise ValueError('Unexpected or encrypted ZIP member')
            name_length, extra_length = header[-2:]
            if raw[30:30 + name_length].decode('utf8') != 'binaural/' + name:
                raise ValueError('ZIP member filename mismatch')
            data_offset = 30 + name_length + extra_length
            if data_offset + compressed_size > len(raw):
                raise ValueError('ZIP header exceeds range allowance')
            data = zlib.decompress(raw[data_offset:data_offset + compressed_size], -15)
            if len(data) != 17280080 or format(zlib.crc32(data), '08x') != crc:
                raise ValueError('ZIP member CRC mismatch')
            temp = path.with_suffix('.part')
            temp.write_bytes(data)
            temp.replace(path)
            break
        except (OSError, EOFError, ValueError, zlib.error, http.client.IncompleteRead) as error:
            if attempt == 7:
                raise
            print('RETRY', id, attempt + 1, type(error).__name__, str(error)[:120], flush=True)
            time.sleep(min(attempt + 2, 8))
    result = {'id': id, 'file': path.name, 'city': city, 'location': location,
              'upstream_name': name, 'bytes': len(data), 'zip_crc32': crc,
              'sha256': hashlib.sha256(data).hexdigest(), 'split': 'holdout'}
    print('WORLD_VERIFIED', id, city, location, flush=True)
    return result


def main():
    metadata = (DEST / 'upstream_metadata.json').read_bytes()
    if hashlib.md5(metadata).hexdigest() != METADATA_MD5:
        raise ValueError('Upstream metadata checksum mismatch')
    catalog = json.loads(metadata)
    choices = []
    for id, city, location in SELECTION:
        item = catalog[id]
        if item['City'] != city or item['Location'] != location:
            raise ValueError('Upstream metadata differs from selected location: ' + id)
        filename = item['Binaural filename']
        if filename != id + '_segment_binaural.wav':
            raise ValueError('Unexpected audio filename')
        choices.append((id, city, location, filename))
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(fetch, choices))
    manifest = {'dataset': 'Urban Soundscapes of the World',
                'creators': ['Bert De Coensel', 'Dick Botteldooren', 'Sun Kang', 'Timothy Van Renterghem'],
                'source': 'https://zenodo.org/records/10106181', 'doi': '10.5281/zenodo.10106181',
                'license': 'CC-BY-4.0', 'split': 'holdout',
                'selection': 'Two locations per city selected using metadata before audio analysis.',
                'upstream_metadata_md5': METADATA_MD5,
                'upstream_binaural_zip_md5': 'eb95377d6ed5b604480931e17c5eddee',
                'checksum_note': 'Selected WAV members verified by archive CRC; full 2 GB ZIP was not downloaded.',
                'files': results}
    dest = DEST / 'manifest.json'
    if dest.exists() and json.loads(dest.read_text(encoding='utf8')) != manifest:
        raise FileExistsError('Existing holdout manifest differs; preserving it')
    dest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print('WORLD_MANIFEST_VERIFIED recordings=', len(results), 'cities=', len({x['city'] for x in results}), flush=True)


if __name__ == '__main__':
    main()
