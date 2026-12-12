import io
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import struct
import zlib
import wave
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments'))
import snr_target as snr
import generate_snr_cases as casegen
import fetch_urban_world_subset as fetchworld
from evaluate_snr_ranker import checks


@pytest.fixture(scope='module')
def quiet_background():
    return np.random.default_rng(1234).normal(0, .0001, (8 * snr.RATE, 2))


def test_levels_use_the_same_event_and_known_snr_without_a_floor(quiet_background):
    original = quiet_background.copy()
    output = {level: snr.add_target(quiet_background, 'sample-a', 0, level)
              for level in snr.LEVEL_DB}
    labels = [v[1] for v in output.values()]
    assert np.array_equal(quiet_background, original)
    for name in ('start', 'end', 'frequency_hz', 'channel', 'start_sample', 'end_sample'):
        assert len({label[name] for label in labels}) == 1
    for name, (mixture, label) in output.items():
        assert label['float_snr_db'] == pytest.approx(snr.LEVEL_DB[name], abs=1e-7)
        other = 1 if label['channel'] == 'left' else 0
        assert np.array_equal(mixture[:, other], original[:, other])
    amplitudes = [x['amplitude'] for x in labels]
    assert amplitudes[0] < amplitudes[1] < amplitudes[2]
    assert amplitudes[0] < .0005 and amplitudes[1] < .0005
    assert amplitudes[1] / amplitudes[0] == pytest.approx(np.sqrt(10), rel=1e-8)
    assert amplitudes[2] / amplitudes[1] == pytest.approx(np.sqrt(10), rel=1e-8)


def test_pcm16_snr_is_measured_for_every_gain_and_is_reproducible(quiet_background):
    rows = snr.build_examples(quiet_background, 'clip', 9)
    again = snr.build_examples(quiet_background, 'clip', 9)
    assert len(rows) == 12 and [x['raw'] for x in rows] == [x['raw'] for x in again]
    assert len({x['shared_peak_scale'] for x in rows}) == 1
    for row in rows:
        with wave.open(io.BytesIO(row['raw']), 'rb') as wav:
            assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (2, 2, snr.RATE)
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2')
            assert np.max(np.abs(pcm.astype(np.int32))) < 32767
        if row['truth']:
            assert abs(row['truth']['pcm16_snr_db'] - snr.LEVEL_DB[row['kind']]) <= snr.MAX_ENCODING_ERROR_DB
            assert row['truth']['pcm16_error_db'] <= snr.MAX_ENCODING_ERROR_DB
    for condition in snr.CONDITIONS:
        scores = [next(x for x in rows if x['condition'] == condition and x['kind'] == level)['truth']['pcm16_snr_db']
                  for level in snr.LEVEL_DB]
        assert scores[0] < scores[1] < scores[2]


def test_silent_bad_shape_and_invalid_values_are_not_mislabelled(quiet_background):
    with pytest.raises(snr.CalibrationError, match='silent'):
        snr.build_examples(np.zeros_like(quiet_background), 'silent', 0)
    with pytest.raises(ValueError, match='stereo'):
        snr.add_target(quiet_background[:, 0], 'mono', 0, 'weak')
    invalid = quiet_background.copy()
    invalid[0, 0] = np.nan
    with pytest.raises(ValueError, match='finite'):
        snr.add_target(invalid, 'nan', 0, 'weak')
    with pytest.raises(ValueError, match='Unknown'):
        snr.add_target(quiet_background, 'bad-level', 0, 'unknown')
    with pytest.raises(ValueError, match='eight seconds'):
        snr.add_target(quiet_background[:100], 'short', 0, 'weak')


def test_unmeasurable_pcm_is_rejected(monkeypatch, quiet_background):
    original = snr._encode_samples
    def zero_pcm(samples, rate):
        raw, pcm = original(samples, rate)
        return raw, np.zeros_like(pcm)
    monkeypatch.setattr(snr, '_encode_samples', zero_pcm)
    with pytest.raises(snr.CalibrationError, match='unmeasurable'):
        snr.build_examples(quiet_background, 'clip', 0)


def test_common_scale_prevents_clipping(quiet_background):
    bg = quiet_background.copy() * 1000
    bg[100, 0] = 2.0
    rows = snr.build_examples(bg, 'loud', 0)
    assert all(x['shared_peak_scale'] < .5 for x in rows)
    assert len(rows) == 12


def test_case_generator_records_verified_snr_and_skips_failed_clip(monkeypatch):
    root = ROOT / 'experiments/test-tmp'
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='snr-cases-', dir=root) as directory:
        temp = Path(directory)
        source = temp / 'fixture.wav'
        source.write_bytes(b'fixture file with verified hash')
        noise = np.random.default_rng(4).normal(0, .0001, (30 * snr.RATE, 2))
        monkeypatch.setattr(casegen, 'CASES', temp / 'cases')
        monkeypatch.setattr(casegen, 'audio_from_file', lambda path: noise)
        monkeypatch.setattr(casegen.stereo_locator, 'locate', lambda raw: {'candidates': []})
        monkeypatch.setattr(casegen.stereo_locator_v2, 'locate', lambda raw: {'candidates': []})
        original_build = snr.build_examples
        def build_or_exclude(bg, source_id, offset):
            if offset == 9:
                raise snr.CalibrationError('synthetic calibration exclusion')
            return original_build(bg, source_id, offset)
        monkeypatch.setattr(snr, 'build_examples', build_or_exclude)
        casegen.generate_one('fixture', source, casegen.sha(source), 'train')
        path = temp / 'cases/train/fixture.json'
        result = json.loads(path.read_text(encoding='utf8'))
        assert len(result['cases']) == 24
        assert result['excluded_clips'] == [{'offset_s': 9, 'reason': 'synthetic calibration exclusion'}]
        assert all(abs(row['truth']['pcm16_snr_db'] - snr.LEVEL_DB[row['kind']]) <= 1
                   for row in result['cases'] if row['truth'] is not None)
        # Existing matching cache is reused; no user data is overwritten.
        before = path.read_bytes()
        casegen.generate_one('fixture', source, casegen.sha(source), 'train')
        assert path.read_bytes() == before


def test_holdout_generation_requires_freeze(monkeypatch):
    root = ROOT / 'experiments/test-tmp'
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='snr-freeze-', dir=root) as directory:
        monkeypatch.setattr(casegen, 'ART', Path(directory))
        with pytest.raises(ValueError, match='frozen'):
            casegen.check_freeze()


def test_holdout_freeze_detects_modified_inputs(monkeypatch):
    root = ROOT / 'experiments/test-tmp'
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='snr-freeze-integrity-', dir=root) as directory:
        temp = Path(directory)
        art = temp / 'study'; art.mkdir()
        data = temp / 'data'; (data / 'urban_world').mkdir(parents=True)
        source = temp / 'source.py'; source.write_text('before', encoding='utf8')
        (data / 'urban_world/manifest.json').write_text(json.dumps({'files': [{'sha256': 'expected'}]}), encoding='utf8')
        freeze = {'experiment': 'snr-study-v3', 'hashes_sha256': {'source.py': casegen.sha(source)},
                  'holdout_source_sha256': ['expected']}
        (art / 'freeze.json').write_text(json.dumps(freeze), encoding='utf8')
        monkeypatch.setattr(casegen, 'ROOT', temp)
        monkeypatch.setattr(casegen, 'DATA', data)
        monkeypatch.setattr(casegen, 'ART', art)
        casegen.check_freeze()
        source.write_text('after', encoding='utf8')
        with pytest.raises(ValueError, match='Frozen input changed'):
            casegen.check_freeze()


def test_range_download_verifies_crc_and_preserves_existing_file(monkeypatch):
    root = ROOT / 'experiments/test-tmp'
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='world-fetch-', dir=root) as directory:
        temp = Path(directory)
        data = bytes(17280080)
        compressor = zlib.compressobj(level=6, wbits=-15)
        compressed = compressor.compress(data) + compressor.flush()
        name = 'RTEST_segment_binaural.wav'
        member = ('binaural/' + name).encode()
        crc = format(zlib.crc32(data), '08x')
        header = struct.pack('<IHHHHHIIIHH', 0x04034b50, 20, 0, 8, 0, 0,
                             int(crc, 16), len(compressed), len(data), len(member), 0)
        body = header + member + compressed
        end = 30 + 4096 + len(compressed) - 1
        body += bytes(end + 1 - len(body))
        size = len(body) + 1
        class FakeResponse:
            status = 206
            headers = {'Content-Range': f'bytes 0-{end}/{size}'}
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return body
        monkeypatch.setattr(fetchworld, 'DEST', temp)
        monkeypatch.setattr(fetchworld, 'INDEX', {'RTEST': (0, len(compressed), crc)})
        monkeypatch.setattr(fetchworld, 'SIZE', size)
        monkeypatch.setattr(fetchworld, 'urlopen', lambda *args, **kwargs: FakeResponse())
        result = fetchworld.fetch(('RTEST', 'Test City', 'Test Location', name))
        assert result['zip_crc32'] == crc and result['sha256'] == hashlib.sha256(data).hexdigest()
        assert (temp / 'RTEST.wav').read_bytes() == data
        # A mismatching pre-existing file is not replaced.
        (temp / 'RTEST.wav').write_bytes(b'keep me')
        with pytest.raises(FileExistsError, match='Preserving'):
            fetchworld.fetch(('RTEST', 'Test City', 'Test Location', name))
        assert (temp / 'RTEST.wav').read_bytes() == b'keep me'


def test_release_checks_use_both_hit_rate_and_background_triggers():
    def result(hits, alerts):
        return {'summary': {k: {'positive_cases': 100, 'top3_hits': hits,
                                'unmodified_background_cases': 20, 'background_alerts': alerts}
                            for k in snr.CONDITIONS}}
    assert checks(result(60, 2), result(58, 1), result(60, 0))['all_criteria_pass']
    assert not checks(result(60, 2), result(56, 1), result(60, 0))['all_criteria_pass']
    assert not checks(result(60, 2), result(60, 2), result(60, 2))['all_criteria_pass']
    mismatched = result(60, 2)
    mismatched['summary']['none']['positive_cases'] = 99
    with pytest.raises(ValueError, match='different inputs'):
        checks(result(60, 2), mismatched, result(60, 0))
