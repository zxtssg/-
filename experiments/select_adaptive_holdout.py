"""Preselect new held-out sites from metadata only; never inspect their audio."""
from pathlib import Path
import hashlib
import json
import math
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'experiments/datasets/urban_world'
OUTPUT = ROOT / 'experiments/adaptive_holdout_selection.json'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def distance_km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    value = math.sin((lat1-lat2)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon1-lon2)/2)**2
    return 12742 * math.asin(min(1.0, math.sqrt(value)))


def select(metadata, previous):
    seen = {item['id'] for item in previous['files']}
    by_city = defaultdict(list)
    for item in previous['files']:
        point = metadata[item['id']]
        by_city[item['city']].append((float(point['Latitude']), float(point['Longitude'])))
    result = []
    for city in sorted(by_city):
        chosen = []
        for id, value in sorted(metadata.items()):
            if (id in seen or value.get('City') != city or
                    value.get('Binaural filename') != id + '_segment_binaural.wav'):
                continue
            try:
                point = (float(value['Latitude']), float(value['Longitude']))
            except (KeyError, ValueError, TypeError):
                continue
            if not all(math.isfinite(x) for x in point):
                continue
            distance = min(distance_km(point, old) for old in by_city[city])
            if distance < .5 or any(distance_km(point, other) < .5 for other in chosen):
                continue
            chosen.append(point)
            result.append({'id': id, 'city': city, 'location': value['Location'],
                           'upstream_name': value['Binaural filename'],
                           'latitude': point[0], 'longitude': point[1],
                           'nearest_previous_site_km': round(distance, 6)})
            if len(chosen) == 2:
                break
        if len(chosen) != 2:
            raise ValueError('Not enough separated new sites in ' + city)
    return result


def main():
    metadata_path = DATA / 'upstream_metadata.json'
    previous_path = DATA / 'manifest.json'
    metadata = json.loads(metadata_path.read_text(encoding='utf8'))
    previous = json.loads(previous_path.read_text(encoding='utf8'))
    chosen = select(metadata, previous)
    payload = {'source': 'https://zenodo.org/records/10106181',
               'metadata_sha256': sha(metadata_path), 'previous_manifest_sha256': sha(previous_path),
               'selection_rule': 'Two earliest sorted eligible IDs per city, at least 0.5 km from previous sites and each other; metadata only.',
               'limitation': 'Same cities, dataset and recording setup as development; not unseen-device or unseen-city testing.',
               'files': chosen}
    if OUTPUT.exists():
        if json.loads(OUTPUT.read_text(encoding='utf8')) != payload:
            raise FileExistsError('Preserving different existing selection')
    else:
        OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print('PRESELECTED_HOLDOUT recordings=', len(chosen), 'cities=', len({x['city'] for x in chosen}),
          'ids=', ','.join(x['id'] for x in chosen), flush=True)


if __name__ == '__main__':
    main()
