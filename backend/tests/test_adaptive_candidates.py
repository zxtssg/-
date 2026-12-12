import io
import json
from pathlib import Path
import sys
import tempfile
import wave
import zipfile
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'experiments'))
import stereo_locator
import stereo_locator_v2
import stereo_locator_adaptive as adaptive
import stereo_adaptive_ranker as ranker
import stereo_adaptive_hybrid as hybrid
import select_adaptive_holdout as selection
import fetch_adaptive_holdout as fetch
import generate_adaptive_cases as generated
import train_adaptive_ranker as training
from evaluate_adaptive_ranker import acceptance
from evaluate_hybrid_study import combine_results


def audio():
    rate = 22050
    rng = np.random.default_rng(22)
    x = rng.normal(0, .025, (8 * rate, 2))
    t = np.arange(len(x)) / rate
    x[:, 1] += .03 * np.sin(2*np.pi*2400*t) * ((t >= 4) & (t < 6))
    out = io.BytesIO()
    with wave.open(out, 'wb') as wav:
        wav.setnchannels(2); wav.setsampwidth(2); wav.setframerate(rate)
        wav.writeframes((x * 32767).astype('<i2').tobytes())
    return out.getvalue()


def old_fields(candidate):
    return {key: candidate[key] for key in ('start', 'end', 'frequency_hz', 'channel', 'score',
                                             'prominence_db', 'channel_difference', 'support_frames')}


def test_expanded_profile_reproduces_old_top_three_before_expansion():
    raw = audio()
    result = adaptive.candidate_lists(raw, profile='expanded')
    assert [old_fields(x) for x in result['original'][:3]] == stereo_locator.locate(raw)['candidates']
    assert [old_fields(x) for x in result['adjusted'][:3]] == stereo_locator_v2.locate(raw)['candidates']
    assert result['gain_adjustment'] == stereo_locator_v2.locate(raw)['gain_adjustment']


def test_adaptive_pool_is_bounded_deduplicated_and_deterministic():
    raw = audio()
    a = adaptive.candidate_lists(raw)
    b = adaptive.candidate_lists(raw)
    assert a == b
    assert len(a['original']) <= 12 and len(a['adjusted']) <= 12
    values = adaptive.pool(a['original'], a['adjusted'])
    assert len(values) <= 24
    assert all(x['source'] in ('original', 'gain_adjusted') for x in values)
    assert all(not adaptive.same_event(x, y) for i, x in enumerate(values) for y in values[i+1:])
    assert adaptive.pool(a['original'], a['adjusted'], max_candidates=0) == []
    assert any(x['channel'] == 'right' and abs(x['frequency_hz'] - 2400) < 20 for x in values)
    expanded = adaptive.candidate_lists(raw, profile='sensitive', limit=24)
    assert len(expanded['original']) <= 24 and len(expanded['adjusted']) <= 24
    assert len(adaptive.pool(expanded['original'], expanded['adjusted'], max_candidates=48)) <= 48


def test_ranker_uses_explainable_features_and_caps_output():
    candidate = {'start': 1., 'end': 2., 'frequency_hz': 1000., 'channel': 'right',
                 'score': .5, 'prominence_db': 8., 'channel_difference': .4, 'support_frames': 8,
                 'source': 'original', 'temporal_excess_db': 12., 'global_excess_db': 15.}
    other = {**candidate, 'frequency_hz': 4000., 'source_id': 'secret', 'label': 'not-a-feature'}
    assert np.array_equal(ranker.features(candidate), ranker.features(other))
    model = {'version': ranker.VERSION, 'features': list(ranker.FEATURES),
             'mean': [0.]*8, 'scale': [1.]*8, 'weights': [0.]*8, 'bias': 0.}
    assert ranker.scores([candidate], model) == [.5]
    assert len(ranker.rank([candidate]*6, model, limit=99)) == 3
    with pytest.raises(ValueError, match='parameters'):
        ranker.scores([candidate], {**model, 'scale': [0.]*8})


def test_hybrid_preserves_baseline_before_distinct_new_candidates():
    def c(hz, score):
        return {'start': 1., 'end': 2., 'frequency_hz': hz, 'channel': 'right', 'model_score': score}
    baseline = [c(1000, .6), c(2000, .7)]
    added = [c(1020, .99), c(3000, .95), c(4000, .9)]
    merged = hybrid.merge(baseline, added)
    assert [x['frequency_hz'] for x in merged] == [1000, 2000, 3000]
    assert [x['model_variant'] for x in merged] == ['baseline', 'baseline', 'adaptive']
    assert hybrid.merge(baseline, added, limit=0) == []
    assert len(hybrid.merge(baseline, added, limit=99)) == 3


def test_hybrid_comparison_preserves_baseline_hits_and_checks_pairing():
    truth = {'start': 1., 'end': 2., 'frequency_hz': 1000., 'channel': 'right'}
    old_candidate = {'start': 1., 'end': 2., 'frequency_hz': 1000., 'channel': 'right', 'model_score': .6}
    new_candidate = {'start': 1., 'end': 2., 'frequency_hz': 2000., 'channel': 'right', 'model_score': .99}
    common = {'source': 'a', 'offset_s': 0, 'condition': 'none', 'kind': 'weak', 'truth': truth,
              'pool_oracle': True}
    old = {'cases': [{**common, 'candidates': [old_candidate]}]}
    new = {'cases': [{**common, 'candidates': [new_candidate]}]}
    result = combine_results(old, new)
    assert result['summary']['none']['top3_hits'] == 1
    assert [x['model_variant'] for x in result['cases'][0]['candidates']] == ['baseline', 'adaptive']
    with pytest.raises(ValueError, match='Unpaired'):
        combine_results(old, {'cases': [{**common, 'offset_s': 9, 'candidates': []}]})


def test_invalid_and_silent_audio_are_handled():
    with pytest.raises((ValueError, wave.Error, EOFError)):
        adaptive.candidate_lists(b'not a wav')
    with pytest.raises(ValueError, match='profile'):
        adaptive.candidate_lists(audio(), profile='bad')
    x = np.zeros((22050, 2), dtype='<i2')
    out = io.BytesIO()
    with wave.open(out, 'wb') as wav:
        wav.setnchannels(2); wav.setsampwidth(2); wav.setframerate(22050); wav.writeframes(x.tobytes())
    result = adaptive.candidate_lists(out.getvalue())
    assert result['original'] == [] and result['adjusted'] == []


def test_site_selection_is_separated_and_disjoint():
    metadata = {}
    previous = {'files': []}
    for city_number in range(9):
        city = f'City {city_number}'
        for i in range(4):
            id = f'R{city_number:02d}{i:02d}'
            metadata[id] = {'City': city, 'Location': f'location {i}',
                            'Latitude': city_number * 2.0, 'Longitude': i * .02,
                            'Binaural filename': id + '_segment_binaural.wav'}
            if i < 2:
                previous['files'].append({'id': id, 'city': city})
    chosen = selection.select(metadata, previous)
    assert len(chosen) == 18 and len({x['city'] for x in chosen}) == 9
    assert not ({x['id'] for x in chosen} & {x['id'] for x in previous['files']})
    assert all(x['nearest_previous_site_km'] >= .5 for x in chosen)
    for i, x in enumerate(chosen):
        for y in chosen[i+1:]:
            if x['city'] == y['city']:
                assert selection.distance_km((x['latitude'], x['longitude']), (y['latitude'], y['longitude'])) >= .5


def test_central_directory_parser_uses_verified_range(monkeypatch):
    memory = io.BytesIO()
    memory.write(bytes(66000))
    with zipfile.ZipFile(memory, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('binaural/example.wav', b'test stereo data')
    raw = memory.getvalue()
    start = len(raw) - 65536
    class Fake:
        status = 206
        headers = {'Content-Range': f'bytes {start}-{len(raw)-1}/{len(raw)}'}
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return raw[start:]
    monkeypatch.setattr(fetch.original, 'SIZE', len(raw))
    monkeypatch.setattr(fetch, 'urlopen', lambda *args, **kwargs: Fake())
    index, digest = fetch.central_index()
    assert index['binaural/example.wav'][3] == len(b'test stereo data') and len(digest) == 64


def test_training_produces_valid_eight_feature_model():
    rng = np.random.default_rng(25)
    x = np.r_[rng.normal(-1, .1, (12, 8)), rng.normal(1, .1, (12, 8))]
    y = np.r_[np.zeros(12), np.ones(12)]
    model = training.fit(x, y, .01)
    assert model['version'] == ranker.VERSION and model['features'] == list(ranker.FEATURES)
    assert len(model['weights']) == 8
    z = (x-np.asarray(model['mean']))/np.asarray(model['scale'])
    scores = z @ np.asarray(model['weights']) + model['bias']
    assert scores[:12].mean() < scores[12:].mean()


def test_frozen_test_gate_and_case_generator(monkeypatch):
    root = ROOT/'experiments/test-tmp'; root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='adaptive-cases-', dir=root) as directory:
        temp = Path(directory)
        monkeypatch.setattr(generated, 'ART', temp/'study')
        with pytest.raises(ValueError, match='frozen model'):
            generated.check_freeze()
        monkeypatch.setattr(generated, 'CASES', temp/'cases')
        source = temp/'fixture.wav'; source.write_bytes(b'source fixture')
        noise = np.random.default_rng(44).normal(0, .01, (30*22050, 2))
        monkeypatch.setattr(generated, 'audio_from_file', lambda p: noise)
        monkeypatch.setattr(generated.stereo_locator, 'locate', lambda raw: {'candidates': []})
        monkeypatch.setattr(generated.stereo_locator_v2, 'locate', lambda raw: {'candidates': []})
        monkeypatch.setattr(generated.adaptive, 'candidate_lists',
                            lambda raw, **kwargs: {'original': [], 'adjusted': []})
        generated.generate_one('fixture', source, generated.sha(source), 'train', None)
        path = temp/'cases/train/fixture.json'; result = json.loads(path.read_text(encoding='utf8'))
        assert len(result['cases']) == 36 and result['excluded_clips'] == []
        assert all(row['truth'] is None or row['truth']['pcm16_error_db'] <= 1 for row in result['cases'])
        before = path.read_bytes()
        generated.generate_one('fixture', source, generated.sha(source), 'train', None)
        assert path.read_bytes() == before


def test_holdout_freeze_detects_changed_code(monkeypatch):
    root = ROOT/'experiments/test-tmp'; root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='adaptive-freeze-', dir=root) as directory:
        temp = Path(directory); art = temp/'study'; art.mkdir()
        data = temp/'data'; (data/'urban_world_adaptive_test').mkdir(parents=True)
        code = temp/'code.py'; code.write_text('before', encoding='utf8')
        (data/'urban_world_adaptive_test/manifest.json').write_text(
            json.dumps({'files': [{'sha256': 'known-source'}]}), encoding='utf8')
        freeze = {'experiment': 'adaptive-pool-v1', 'hashes_sha256': {'code.py': generated.sha(code)},
                  'holdout_sha256': ['known-source']}
        (art/'freeze.json').write_text(json.dumps(freeze), encoding='utf8')
        monkeypatch.setattr(generated, 'ART', art); monkeypatch.setattr(generated, 'DATA', data)
        monkeypatch.setattr(generated, 'ROOT', temp)
        generated.check_freeze()
        code.write_text('after', encoding='utf8')
        with pytest.raises(ValueError, match='Frozen input changed'):
            generated.check_freeze()


def test_acceptance_requires_weak_gain_and_limits_background():
    def result(weak, hits, alerts):
        return {'summary': {k: {'positive_cases': 162, 'top3_hits': hits,
                                'unmodified_background_cases': 54, 'background_alerts': alerts}
                            for k in training.CONDITIONS},
                'cases': [{'condition': k, 'kind': kind, 'hit': i < (weak if kind == 'weak' else 50),
                           'pool_oracle': True} for k in training.CONDITIONS
                          for kind in ('weak', 'medium', 'strong') for i in range(54)]}
    assert acceptance(result(25, 125, 1), result(28, 128, 3))['all_criteria_pass']
    assert not acceptance(result(25, 125, 1), result(27, 127, 1))['all_criteria_pass']
    assert not acceptance(result(25, 125, 1), result(28, 128, 4))['all_criteria_pass']
