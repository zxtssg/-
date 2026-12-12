"""Experimental locator using the frozen SNR-trained candidate ranker."""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import stereo_locator
import stereo_locator_v2
from stereo_light_ranker import pool, rank

MODEL_SHA256 = '3ff47210097fad877eb89e8882fd48f54343ad3bd5273614f8bd2e8862cd0a1c'
VERSION = 'stereo-locator-snr-model-3ff47210097f'
MODEL_PATH = Path(__file__).with_name('stereo_snr_model.json')


def load_model():
    raw = MODEL_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != MODEL_SHA256:
        raise ValueError('实验定位模型文件校验失败')
    model = json.loads(raw)
    if model.get('experiment_variant') != 'snr-v3':
        raise ValueError('实验定位模型版本不匹配')
    threshold = float(model['threshold'])
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError('实验定位模型阈值无效')
    return model


def locate(raw: bytes, *, limit: int = 3) -> dict:
    """Rank the same original/equalized candidate pool used in the study."""
    model = load_model()
    original = stereo_locator.locate(raw)
    adjusted = stereo_locator_v2.locate(raw)
    ranked = rank(pool(original['candidates'], adjusted['candidates']), model, limit=limit)
    candidates = [candidate for candidate in ranked if candidate['model_score'] > model['threshold']]
    return {'version': VERSION, 'duration': original['duration'], 'candidates': candidates,
            'gain_adjustment': adjusted['gain_adjustment'],
            'model_sha256': MODEL_SHA256, 'threshold': model['threshold'],
            'limitations': '实验性模型只排序窄带候选，分数不是概率；弱线索可能漏检。'}
