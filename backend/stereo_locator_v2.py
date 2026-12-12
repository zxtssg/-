"""Experimental conservative channel-gain equalisation for the locator.

This is intentionally separate from v1 so queued tasks and prior reports keep
their original meaning. Input is the same bounded 16-bit PCM stereo WAV as v1.
"""
from __future__ import annotations

import io
import wave
import numpy as np

from stereo_locator import locate as locate_v1

VERSION = 'stereo-locator-v2-experimental'


def locate(raw: bytes, *, limit: int = 3) -> dict:
    with wave.open(io.BytesIO(raw), 'rb') as wav:
        rate, frames = wav.getframerate(), wav.getnframes()
        if wav.getnchannels()!=2 or wav.getsampwidth()!=2 or wav.getcomptype()!='NONE':
            raise ValueError('定位器需要双声道 16 位 PCM WAV')
        if not 8000<=rate<=96000 or not .5<=frames/rate<=60:
            raise ValueError('录音采样率或时长不在支持范围内')
        audio=np.frombuffer(wav.readframes(frames),dtype='<i2').reshape(-1,2).astype(np.float64)/32768
    # Median over 100 ms frames makes short one-sided signals less influential.
    frame=max(1,rate//10)
    usable=(len(audio)//frame)*frame
    blocks=audio[:usable].reshape(-1,frame,2)
    rms=np.sqrt(np.mean(blocks*blocks,axis=1))
    valid=(rms[:,0]>1e-4)&(rms[:,1]>1e-4)
    ratio=float(np.median(np.log((rms[valid,0]+1e-12)/(rms[valid,1]+1e-12)))) if valid.any() else 0.0
    db=float(np.clip(20*ratio/np.log(10),-6,6))
    factors=[1.,1.]
    # Avoid treating small natural binaural imbalances as equipment imbalance.
    if abs(db)>=2.0:
        factors[0 if db>0 else 1]=10**(-abs(db)/20)
    audio*=np.asarray(factors)
    out=io.BytesIO()
    with wave.open(out,'wb') as wav:
        wav.setnchannels(2);wav.setsampwidth(2);wav.setframerate(rate)
        wav.writeframes((np.clip(audio,-1,1)*32767).astype('<i2').tobytes())
    result=locate_v1(out.getvalue(),limit=limit)
    result['version']=VERSION
    result['gain_adjustment']={'estimated_left_over_right_db':round(db,2),
                               'left_factor':round(factors[0],4),'right_factor':round(factors[1],4),
                               'valid_frames':int(valid.sum())}
    result['limitations']+=' 全局声道均衡也可能压低真实空间差异。'
    return result
