import hashlib
import json
from pathlib import Path
import tempfile
import pytest
from sqlalchemy.orm import Session
from test_game import create, get, join, post, role, close_database
import forensics
import forensics_workerfix
import main
import stereo_locator
import stereo_locator_v2
import stereo_locator_snr_model as ml
from stereo_light_ranker import pool, rank

ROOT = Path(__file__).resolve().parents[2]


def test_runtime_ranking_matches_the_frozen_offline_rule():
    raw = main.sound()
    original = stereo_locator.locate(raw)
    adjusted = stereo_locator_v2.locate(raw)
    model = ml.load_model()
    expected = [c for c in rank(pool(original['candidates'], adjusted['candidates']), model)
                if c['model_score'] > model['threshold']]
    result = ml.locate(raw)
    assert result['version'] == ml.VERSION and result['model_sha256'] == ml.MODEL_SHA256
    assert result['candidates'] == expected and len(result['candidates']) <= 3
    assert any(c['channel'] == 'right' and abs(c['frequency_hz'] - 2400) < 20 for c in result['candidates'])
    assert ml.locate(raw, limit=0)['candidates'] == []
    assert hashlib.sha256(ml.MODEL_PATH.read_bytes()).hexdigest() == ml.MODEL_SHA256


def test_altered_packaged_model_fails_checksum(monkeypatch):
    root = ROOT / 'experiments/test-tmp'
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='snr-model-', dir=root) as directory:
        altered = Path(directory) / 'model.json'
        altered.write_text('{}', encoding='utf8')
        monkeypatch.setattr(ml, 'MODEL_PATH', altered)
        with pytest.raises(ValueError, match='校验失败'):
            ml.load_model()


def test_model_mode_is_explicit_private_and_preserves_existing_mode():
    code, a = create(); b = join(code, '同伴'); role(code, a, 'listener'); role(code, b, 'staff')
    params = {'start': 0, 'end': 8, 'method': 'auto_snr_model'}
    assert post(f'/rooms/{code}/analysis', params, b).status_code == 403
    assert post(f'/rooms/{code}/analysis', {**params, 'end': 7}, a).status_code == 422
    response = post(f'/rooms/{code}/analysis', params, a)
    assert response.status_code == 200
    task = response.json()
    assert task['params']['locator_version'] == ml.VERSION
    assert post(f'/rooms/{code}/analysis', params, a).json()['id'] == task['id']
    assert get(f'/rooms/{code}/analysis/{task["id"]}', b).status_code == 404
    assert forensics.run_once()
    result = get(f'/rooms/{code}/analysis/{task["id"]}', a).json()
    assert result['status'] == 'succeeded'
    assert result['result']['locator']['version'] == ml.VERSION
    assert result['result']['locator']['model_sha256'] == ml.MODEL_SHA256
    assert all(c['model_score'] > result['result']['locator']['threshold']
               for c in result['result']['locator']['candidates'])
    default = post(f'/rooms/{code}/analysis', {'start': 0, 'end': 8, 'method': 'auto'}, a).json()
    assert default['id'] != task['id'] and default['params']['locator_version'] == 'stereo-locator-v1'
    assert forensics.run_once()
    assert get(f'/rooms/{code}/analysis/{default["id"]}', a).json()['status'] == 'succeeded'


def test_workerfix_supports_model_and_rejects_wrong_version():
    code, token = create(); role(code, token, 'listener')
    params = {'start': 0, 'end': 8, 'method': 'auto_snr_model'}
    task = post(f'/rooms/{code}/analysis', params, token).json()
    assert forensics_workerfix.run_once()
    result = get(f'/rooms/{code}/analysis/{task["id"]}', token).json()
    assert result['status'] == 'succeeded' and result['result']['locator']['version'] == ml.VERSION
    code2, token2 = create(); role(code2, token2, 'listener')
    task2 = post(f'/rooms/{code2}/analysis', params, token2).json()
    with Session(main.engine) as db:
        row = db.get(main.AnalysisTask, task2['id']); value = json.loads(row.params)
        value['locator_version'] = 'incorrect-version'; row.params = json.dumps(value); db.commit()
    assert forensics_workerfix.run_once()
    result2 = get(f'/rooms/{code2}/analysis/{task2["id"]}', token2).json()
    assert result2['status'] == 'failed' and '版本不匹配' in result2['error']


def test_both_container_builds_include_the_model_and_ranker():
    for name in ('Dockerfile', 'Dockerfile.workerfix'):
        text = (ROOT / 'backend' / name).read_text(encoding='utf8')
        assert all(x in text for x in ('stereo_light_ranker.py', 'stereo_locator_snr_model.py', 'stereo_snr_model.json'))
