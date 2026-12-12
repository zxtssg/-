"""Explainable linear ranking over an expanded stereo candidate pool."""
from __future__ import annotations
import math
import numpy as np
from scipy.special import expit
from stereo_light_ranker import features as original_features

VERSION = 'stereo-adaptive-ranker-v1'
FEATURES = ('log_prominence', 'channel_difference', 'log_support', 'duration',
            'heuristic_score', 'is_gain_adjusted', 'temporal_excess', 'global_excess')


def features(candidate):
    base = original_features(candidate)
    # The two additional features use relative energy, not a hardcoded target
    # frequency, label, source id, or absolute file volume.
    tail = np.asarray([np.clip(float(candidate['temporal_excess_db']), -30, 80) / 40.,
                       np.clip(float(candidate['global_excess_db']), -30, 80) / 40.], dtype=np.float64)
    values = np.r_[base, tail]
    if not np.isfinite(values).all():
        raise ValueError('Non-finite adaptive candidate features')
    return values


def scores(candidates, model):
    if model.get('version') != VERSION or model.get('features') != list(FEATURES):
        raise ValueError('Unsupported adaptive model version or features')
    mean = np.asarray(model['mean'], dtype=np.float64)
    scale = np.asarray(model['scale'], dtype=np.float64)
    weights = np.asarray(model['weights'], dtype=np.float64)
    bias = float(model['bias'])
    if (mean.shape != (len(FEATURES),) or scale.shape != mean.shape or weights.shape != mean.shape or
            not np.isfinite(mean).all() or not np.isfinite(scale).all() or not np.isfinite(weights).all() or
            not math.isfinite(bias) or not (scale > 0).all()):
        raise ValueError('Invalid adaptive model parameters')
    if not candidates:
        return []
    matrix = np.stack([features(x) for x in candidates])
    return expit(((matrix-mean)/scale) @ weights + bias).tolist()


def rank(candidates, model, *, limit=3):
    ordered = sorted(zip(candidates, scores(candidates, model)), key=lambda x: x[1], reverse=True)
    return [dict(item, model_score=float(value)) for item, value in ordered[:max(0, min(int(limit), 3))]]
