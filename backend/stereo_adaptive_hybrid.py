"""Preserve baseline alerts first, then append distinct adaptive candidates."""
from stereo_locator_v2_fusion import same_event

VERSION = 'stereo-adaptive-hybrid-v1'


def merge(baseline, adaptive, *, limit=3):
    """No comparison of scores from different, uncalibrated models."""
    limit = max(0, min(int(limit), 3))
    if not limit:
        return []
    result = []
    for candidates, model in ((baseline, 'baseline'), (adaptive, 'adaptive')):
        for candidate in candidates:
            if any(same_event(candidate, existing) for existing in result):
                continue
            result.append(dict(candidate, model_variant=model))
            if len(result) == limit:
                return result
    return result
