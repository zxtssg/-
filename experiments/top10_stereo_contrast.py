"""Experiment-only wider candidate shortlist. The original detector and its hashes stay intact."""
import math
import numpy as np
from scipy.ndimage import maximum_filter
import stereo_background_contrast as v1
import weak_path_oracle as w
import audit_weak_path as a


def candidates(f,t,ev,limit=10):
    if limit not in (3,10):
        raise ValueError('expected 3 or 10 internal candidates')
    peaks=[]
    for ch in (0,1):
        for slope in v1.GRID:
            s=w.score_map(ev[ch],slope)
            ix=np.flatnonzero((s==maximum_filter(s,size=(7,15),mode='nearest')) & (s>0))
            # Do not widen each slope's peak limit: only the final internal truncation changes.
            for i in ix[np.argsort(s.ravel()[ix])[-3:]]:
                fi,ti=np.unravel_index(i,s.shape)
                peaks.append(w.candidate(f,t,ch,slope,fi,ti,s[fi,ti]))
    kept=[]
    for c in sorted(peaks,key=lambda c:c['score'],reverse=True):
        if any(c['channel']==b['channel'] and abs((c['start']+c['end']-b['start']-b['end'])/2)<.25
               and abs(c['frequencies'][w.HALF]-b['frequencies'][w.HALF])<150 for b in kept):
            continue
        kept.append(c)
        if len(kept)==limit:break
    return kept


def prepare(raw):
    base=a.guard(raw)
    wave,_=a.det.read_audio(raw);f,t,z=w.spectrum(wave);ev=w.whiten(z)
    pool=candidates(f,t,ev)
    for c in pool:
        c['scores']=v1.scores(v1.evidence(c,ev,z))
        c['duplicate']=any(v1.redundant(c,old) for kind,old in base if kind!='old')
    return base,pool


def render(base,pool,limit,threshold):
    if len(base)>3 or limit not in (3,10) or not math.isfinite(threshold):
        raise ValueError('invalid display configuration')
    return v1.select(pool[:limit],3-len(base),threshold)


def detect(raw,threshold):
    base,pool=prepare(raw)
    return base+[('stereo_contrast',c) for c in render(base,pool,10,threshold)]
