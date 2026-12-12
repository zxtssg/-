from pathlib import Path
import json
import sys
import tempfile
import numpy as np
import pytest
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments'))
sys.path.insert(0, str(ROOT / 'backend'))
import train_low_alert_ranker as train
import generate_ihta_low_alert_cases as generator
from evaluate_low_alert_ranker import acceptance


@pytest.fixture
def local_tmp_path():
    root = ROOT / 'experiments' / 'test-tmp'
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='low-alert-', dir=root) as directory:
        yield Path(directory)


def test_threshold_uses_validation_negatives_and_strict_boundary(monkeypatch):
    rows = [{'truth': None, 'score': n / 100} for n in range(1, 21)]
    rows.append({'truth': {'synthetic': True}, 'score': .999})
    monkeypatch.setattr(train.base, 'max_score', lambda row, method, model: row['score'])
    threshold = train.conservative_threshold(rows, {})
    assert threshold == .19
    assert sum(x['score'] > threshold for x in rows if x['truth'] is None) == 1


def test_quantile_rejects_empty_and_invalid(monkeypatch):
    monkeypatch.setattr(train.base, 'max_score', lambda row, method, model: row['score'])
    with pytest.raises(ValueError):
        train.conservative_threshold([], {})
    with pytest.raises(ValueError):
        train.conservative_threshold([{'truth': None, 'score': .5}], {}, 0)


def summaries(hits=65, alerts=1):
    return {'summary': {k: {'positive_cases': 72, 'unmodified_background_cases': 24,
                            'top3_hits': hits, 'background_alerts': alerts}
                        for k in train.CONDITIONS}}


def test_acceptance_requires_less_alerts_and_preserves_hit_rate():
    result = acceptance(summaries(65, 2), summaries(62, 1), summaries(65, 0))
    assert result['all_criteria_pass']
    result = acceptance(summaries(65, 2), summaries(61, 1), summaries(65, 0))
    assert not result['all_criteria_pass'] and not result['hit_drop_at_most_three_per_condition']
    result = acceptance(summaries(65, 2), summaries(65, 2), summaries(65, 2))
    assert not result['all_criteria_pass'] and not result['fewer_alerts_than_old_in_at_least_one_condition']


def test_acceptance_rejects_wrong_test_size():
    bad = summaries()
    bad['summary']['none']['positive_cases'] = 71
    with pytest.raises(ValueError, match='case counts'):
        acceptance(bad, summaries(), summaries())


def test_heldout_audio_accepts_float_and_integer_and_rejects_mono(local_tmp_path):
    tmp_path = local_tmp_path
    floating = np.array([[.125, -.25], [.5, -.5]], dtype=np.float32)
    wavfile.write(tmp_path / 'float.wav', 22050, floating)
    assert np.allclose(generator.audio_from_file(tmp_path / 'float.wav'), floating)
    integer = np.array([[16384, -8192], [8192, -16384]], dtype=np.int16)
    wavfile.write(tmp_path / 'integer.wav', 22050, integer)
    assert np.allclose(generator.audio_from_file(tmp_path / 'integer.wav'), integer / 32768)
    wavfile.write(tmp_path / 'mono.wav', 22050, np.ones(4, dtype=np.float32))
    with pytest.raises(ValueError, match='stereo'):
        generator.audio_from_file(tmp_path / 'mono.wav')


def test_freeze_detects_changed_code(monkeypatch, local_tmp_path):
    tmp_path = local_tmp_path
    study = tmp_path / 'study'
    data = tmp_path / 'data'
    study.mkdir()
    (data / 'ihtapark').mkdir(parents=True)
    frozen_code = tmp_path / 'frozen.py'
    frozen_code.write_text('first', encoding='utf8')
    manifest = {'files': [{'id': 'recording', 'sha256': 'test_hash'}]}
    (data / 'ihtapark' / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
    freeze = {'experiment': 'low-alert-v2', 'hashes_sha256': {'frozen.py': generator.original.sha(frozen_code)},
              'test_source_sha256': ['test_hash'], 'test_sources': ['recording']}
    (study / 'freeze.json').write_text(json.dumps(freeze), encoding='utf8')
    monkeypatch.setattr(generator, 'ROOT', tmp_path)
    monkeypatch.setattr(generator, 'ART', study)
    monkeypatch.setattr(generator, 'DATA', data)
    generator.check_freeze()
    frozen_code.write_text('modified', encoding='utf8')
    with pytest.raises(ValueError, match='Frozen file changed'):
        generator.check_freeze()
