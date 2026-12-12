"""Experimental adjusted-first fusion of original and gain-adjusted candidates."""
from __future__ import annotations

import stereo_locator
import stereo_locator_v2

VERSION='stereo-locator-v2-fusion-experimental'


def same_event(a,b):
    return (a['channel']==b['channel'] and abs(a['frequency_hz']-b['frequency_hz'])<100
            and a['start']<b['end'] and b['start']<a['end'])


def merge(raw,adjusted,limit=3):
    limit=max(0,min(int(limit),3));result=[]
    if not limit:return result
    for candidates,index in [(adjusted,0),(raw,0),(adjusted,1),(raw,1),(adjusted,2),(raw,2)]:
        if index<len(candidates) and not any(same_event(candidates[index],x) for x in result):
            result.append(dict(candidates[index],source='gain_adjusted' if candidates is adjusted else 'original'))
            if len(result)==limit:break
    return result


def locate(raw: bytes, *, limit: int = 3) -> dict:
    original=stereo_locator.locate(raw)
    adjusted=stereo_locator_v2.locate(raw)
    return {'version':VERSION,'duration':original['duration'],
            'candidates':merge(original['candidates'],adjusted['candidates'],limit),
            'gain_adjustment':adjusted['gain_adjustment'],
            'limitations':'双通道候选融合为启发式排序，分数不是概率；真实空间差异可能被增益校正削弱。'}
