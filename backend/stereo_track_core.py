"""Runtime extraction from frozen path experiment, no training dependencies."""
import numpy as np
from scipy import ndimage, signal
RATE=22050; FFT=1024; HOP=256
SLOPES=(-1500.,-1000.,-600.,-300.,-150.,150.,300.,600.,1000.,1500.)
HALF=27; K=np.arange(-HALF,HALF+1); DEN=np.sqrt(len(K)); DF=RATE/FFT; DT=HOP/RATE; CH=('left','right')
def spectrum(wave):
    f, t, z = signal.stft(np.asarray(wave).T, RATE, nperseg=FFT,
                          noverlap=FFT-HOP, boundary=None, padded=False, axis=-1)
    b = (f >= 150) & (f <= 5000)
    return f[b], t, z[..., b, :]

def whiten(z):
    db = 20*np.log10(np.abs(z) + 1e-8)
    vs = []
    for d in db:
        side = np.maximum(ndimage.shift(d, (4, 0), order=0, mode='nearest'),
                          ndimage.shift(d, (-4, 0), order=0, mode='nearest'))
        vs.append(np.clip(.5*(d - np.median(d, axis=1, keepdims=True)) + .5*(d-side), -8, 12))
    return np.asarray(vs, np.float32)

def shifts(slope):
    return [int(round(slope * int(k) * DT / DF)) for k in K]

def score_map(ev, slope):
    # Slice only valid integer-offset rectangles, preserving the original float32 addition order.
    ds = shifts(slope)
    margin = max(map(abs, ds))
    nf, nt = ev.shape
    score = np.full_like(ev, -1e6)
    inner = score[margin:nf-margin, HALF:nt-HALF]
    inner.fill(0)
    for k, d in zip(K, ds):
        inner += ev[margin+d:nf-margin+d, HALF+k:nt-HALF+k]
    inner /= DEN
    return score

def candidate(f, t, ch, slope, fi, ti, score):
    times = t[ti-HALF:ti+HALF+1]
    freqs = f[fi] + slope*(times-t[ti])
    return dict(channel=CH[ch], slope_hz_s=float(slope), score=float(score),
                start=float(times[0]), end=float(times[-1]), times=times, frequencies=freqs,
                support_frames=len(K), fi=int(fi), ti=int(ti))

def supported(ev, z, c):
    ch, fi, ti = CH.index(c['channel']), c['fi'], c['ti']
    bases, frames = fi + np.array(shifts(c['slope_hz_s'])), ti+K
    db = 20*np.log10(np.abs(z[ch])+1e-8)
    idx = np.clip(bases[:,None] + np.arange(-3,4), 0, len(db)-1)
    peaks = idx[np.arange(len(K)), np.argmax(db[idx,frames[:,None]], axis=1)]
    low, high = np.maximum(peaks-4,0), np.minimum(peaks+4,len(db)-1)
    supported = (db[peaks,frames] - np.maximum(db[low,frames],db[high,frames])) >= 4.5
    runs = np.diff(np.flatnonzero(np.r_[True, supported[1:]!=supported[:-1], True]))
    starts = np.r_[0, np.cumsum(runs)[:-1]]
    vals = ev[ch,bases,frames]
    pos = np.maximum(vals, 0)
    shifted = [float(np.sum(ev[ch,bases+d,frames])/DEN) for d in (-8,-5,5,8)
               if np.all((bases+d>=0)&(bases+d<len(db)))]
    flat = float(np.sum(ev[ch,fi,frames])/DEN)
    return dict(peak_support_fraction=float(supported.mean()), longest_unsupported_frames=max(
                (int(n) for n,i in zip(runs,starts) if not supported[i]), default=0),
                mean_abs_peak_offset_hz=float(np.mean(abs(peaks-bases))*DF),
                strongest5_positive_fraction=float(np.sort(pos)[-5:].sum()/max(pos.sum(),1e-12)),
                best_parallel_decoy_score=max(shifted,default=None), zero_slope_score=flat)

def redundant(c, witness):
    if c['channel']!=witness['channel']:
        return False
    lo = max(c['start'],witness['start'])
    hi = min(c['end'],witness['end'])
    if hi-lo < .8*(c['end']-c['start']):
        return False
    t = np.asarray(witness['times'])
    f = np.asarray(witness['frequencies'])
    inside = (t>=lo)&(t<=hi)
    if inside.sum()<5:
        return False
    ts = np.arange(lo,hi+1e-10,w.DT)
    diff = abs(np.interp(ts,c['times'],c['frequencies'])-np.interp(ts,t,f))
    if diff.mean()>60:
        return False
    slope = np.polyfit(t[inside]-lo,f[inside],1)[0]
    return bool(.5 <= slope/c['slope_hz_s'] <= 2.)
