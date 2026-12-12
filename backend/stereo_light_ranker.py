"""Small inspectable linear candidate ranker; no pickle or external ML library.

This module is an offline experiment until evaluation justifies deployment.
It ranks existing v1/v2 candidates rather than detecting new candidates.
"""
from __future__ import annotations

import math
import numpy as np
from scipy.special import expit
from stereo_locator_v2_fusion import same_event

VERSION='stereo-light-ranker-v1-experimental'
FEATURES=('log_prominence','channel_difference','log_support','duration',
          'heuristic_score','is_gain_adjusted')


def pool(original,adjusted):
    """Interleave the two ranked lists and deduplicate; keep all <=6 candidates."""
    result=[]
    for seq,source,i in [(adjusted,'gain_adjusted',0),(original,'original',0),
                         (adjusted,'gain_adjusted',1),(original,'original',1),
                         (adjusted,'gain_adjusted',2),(original,'original',2)]:
        if i<len(seq) and not any(same_event(seq[i],old) for old in result):
            result.append(dict(seq[i],source=source))
    return result


def features(candidate):
    p=max(0.0,float(candidate['prominence_db']))
    support=max(0,int(candidate['support_frames']))
    duration=max(0.0,float(candidate['end'])-float(candidate['start']))
    x=np.asarray([math.log1p(p),float(candidate['channel_difference']),math.log1p(support),
                  min(duration,8.0)/8.0,float(candidate['score']),
                  1.0 if candidate['source']=='gain_adjusted' else 0.0],dtype=np.float64)
    if not np.isfinite(x).all():raise ValueError('Non-finite candidate features')
    return x


def score_candidates(candidates,model):
    if model.get('version')!=VERSION or model.get('features')!=list(FEATURES):
        raise ValueError('Unsupported model version or feature layout')
    mean=np.asarray(model['mean'],dtype=np.float64);scale=np.asarray(model['scale'],dtype=np.float64)
    weights=np.asarray(model['weights'],dtype=np.float64);bias=float(model['bias'])
    if mean.shape!=(len(FEATURES),) or scale.shape!=mean.shape or weights.shape!=mean.shape:
        raise ValueError('Invalid model dimensions')
    if not (np.isfinite(mean).all() and np.isfinite(scale).all() and np.isfinite(weights).all() and
            math.isfinite(bias) and (scale>0).all()):raise ValueError('Invalid model values')
    if not candidates:return []
    matrix=np.stack([features(c) for c in candidates])
    # Class balancing means scores are not calibrated probabilities.
    return expit(((matrix-mean)/scale)@weights+bias).tolist()


def rank(candidates,model,limit=3):
    scores=score_candidates(candidates,model)
    ordered=sorted(zip(candidates,scores),key=lambda pair:pair[1],reverse=True)
    return [dict(c,model_score=float(s)) for c,s in ordered[:max(0,min(int(limit),3))]]
