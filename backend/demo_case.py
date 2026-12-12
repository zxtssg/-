"""Prebuilt, labelled presentation examples; labels never enter inference."""
import json
from functools import lru_cache
from pathlib import Path
import numpy as np

HERE=Path(__file__).resolve().parent/'case_data'/'sweep_demo'

@lru_cache(maxsize=1)
def metadata():
    return json.loads((HERE/'metadata.json').read_text(encoding='utf8'))

@lru_cache(maxsize=2)
def audio(sample):
    name={'demo_signal':'weak_sweep_demo.wav','demo_background':'weak_sweep_background.wav'}.get(sample)
    if name is None:raise ValueError('未知演示录音')
    return (HERE/name).read_bytes()

def reference():
    m=metadata()
    return {'title':m['title'],'truth':m['truth'],'source':m['source'],'source_url':m['source_url'],
            'license':m['license'],'license_url':m['license_url'],'modification':m['modification']}

def matches_reference(candidate,truth):
    """The strict >=50% ±60 Hz, channel and direction rule used in the experiment."""
    if candidate.get('channel')!=truth['channel'] or candidate.get('is_old_guard'):return False
    track=candidate.get('track') or {};ct=np.asarray(track.get('times',[]),float);cf=np.asarray(track.get('frequencies',[]),float)
    if len(ct)<5 or len(cf)!=len(ct) or np.any(~np.isfinite(ct)) or np.any(~np.isfinite(cf)):return False
    hop=256/22050.;t0=1024/(2*22050.);a=max(0,int(np.ceil((truth['start']-t0)/hop-1e-8)));b=int(np.floor((truth['end']-t0)/hop+1e-8));t=t0+np.arange(a,b+1)*hop
    if not len(t):return False
    target=(truth['frequency_end_hz']-truth['frequency_start_hz'])/(truth['end']-truth['start'])
    expected=truth['frequency_start_hz']+target*(t-truth['start']);inside=(t>=candidate['start'])&(t<=candidate['end'])
    if np.mean(inside&(np.abs(np.interp(t,ct,cf)-expected)<=60.))<.5:return False
    segment=(ct>=truth['start'])&(ct<=truth['end'])
    if segment.sum()<5:return False
    slope=float(np.polyfit(ct[segment]-ct[segment][0],cf[segment],1)[0])
    return bool(slope*target>0 and abs(slope)>=abs(target)*.5)

def assess(locator):
    truth=metadata()['truth'];return {'matched':any(matches_reference(c,truth) for c in locator['candidates']),
                                    'rule':'声道正确，至少半段轨迹在 ±60 Hz 内且方向一致'}
