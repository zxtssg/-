"""Read-only instrumentation of the frozen straight-line accumulator (no application imports it)."""
import numpy as np
from scipy import ndimage, signal
from sweep_path_accumulator import RATE, FFT, HOP, SLOPES
from evaluate_sweep_two_branch import strict

HALF = 27
K = np.arange(-HALF, HALF + 1)
DEN = np.sqrt(len(K))
DF, DT = RATE / FFT, HOP / RATE
CH = ('left', 'right')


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


def brief(c):
    if c is None:
        return None
    return dict(channel=c['channel'], start_s=c['start'], end_s=c['end'],
                center_hz=float(c['frequencies'][HALF]), slope_hz_s=c['slope_hz_s'], score=c['score'])


def expected(truth, t):
    slope = (truth['frequency_end_hz']-truth['frequency_start_hz'])/(truth['end']-truth['start'])
    return truth['frequency_start_hz'] + slope*(t-truth['start'])


def centers_and_truth_bins(f, t, truth):
    target_frames = np.flatnonzero((t >= truth['start']) & (t <= truth['end']))
    centers = target_frames[HALF:-HALF]
    frame = centers[:, None] + K
    bins = np.rint((expected(truth, t[frame])-f[0])/DF).astype(int)
    return centers, frame, bins


def oracle(ev, f, t, truth):
    centers, frames, bins = centers_and_truth_bins(f, t, truth)
    slope = (truth['frequency_end_hz']-truth['frequency_start_hz'])/(truth['end']-truth['start'])
    nearest = min(SLOPES, key=lambda s: abs(s-slope))
    anchored = bins[:, HALF, None] + shifts(nearest)
    # Accumulate in detector order, not a differently normalized matched filter.
    def best(b):
        scores = np.cumsum(ev[b, frames], dtype=np.float32, axis=1)[:, -1].copy()
        scores /= DEN
        i = int(scores.argmax())
        return float(scores[i]), float(t[centers[i]])
    true_score, true_time = best(bins)
    grid_score, grid_time = best(anchored)
    return dict(true_score=true_score, true_center_s=true_time, nearest_slope=nearest,
                anchored_grid_score=grid_score, anchored_center_s=grid_time)


def possible_cells(f, t, slope, truth):
    """Conservative geometric prefilter; every maximizer is checked by the frozen strict()."""
    tslope = (truth['frequency_end_hz']-truth['frequency_start_hz'])/(truth['end']-truth['start'])
    if tslope*slope <= 0 or abs(slope) + 1e-8 < abs(tslope)*.5:
        return None
    t0 = FFT/(2*RATE)
    a = max(0, int(np.ceil((truth['start']-t0)/DT-1e-8)))
    b = int(np.floor((truth['end']-t0)/DT+1e-8))
    grid = t0 + np.arange(a, b+1)*DT
    target = expected(truth, grid)
    radius = abs(slope-tslope)*HALF*DT + 60.00001
    centers = np.arange(HALF, len(t)-HALF)
    centers = centers[(t[centers+HALF]>=grid[0]) & (t[centers-HALF]<=grid[-1])]
    idx = []
    for j in centers:
        inside = (grid >= t[j-HALF]) & (grid <= t[j+HALF])
        if 2*inside.sum() < len(grid):
            continue
        fi = np.flatnonzero(np.abs(f-expected(truth, t[j])) <= radius)
        diff = f[fi,None] + slope*(grid[inside]-t[j]) - target[inside]
        ix = fi[2*(np.abs(diff)<=60.00001).sum(axis=1) >= len(grid)]
        idx.extend((int(i), int(j)) for i in ix)
    return np.asarray(idx, dtype=int).reshape(-1, 2) if idx else None


def select_higher(existing, c):
    return c if existing is None or c['score'] > existing['score'] else existing


def bank(ev, f, t, truth=None):
    pooled = []
    best = dict(dense=None, local_peak=None)
    for ch in range(2):
        for slope in SLOPES:
            score = score_map(ev[ch], slope)
            peak = score == ndimage.maximum_filter(score, size=(7,15), mode='nearest')
            ids = np.flatnonzero(peak & (score>0))
            for i in ids[np.argsort(score.ravel()[ids])[-3:]]:
                fi, ti = np.unravel_index(i, score.shape)
                pooled.append(candidate(f, t, ch, slope, fi, ti, score[fi,ti]))
            if truth is None or CH[ch] != truth['channel']:
                continue
            pos = possible_cells(f, t, slope, truth)
            if pos is None:
                continue
            for key, pts in [('dense', pos), ('local_peak', pos[peak[pos[:,0], pos[:,1]]])]:
                order = np.argsort(score[pts[:,0], pts[:,1]])[::-1]
                for i in order:
                    fi, ti = pts[i]
                    val = score[fi, ti]
                    if val <= -1e6 or (key == 'local_peak' and val <= 0) or (best[key] is not None and val <= best[key]['score']):
                        break
                    c = candidate(f,t,ch,slope,fi,ti,val)
                    if strict(c, truth):
                        best[key] = c
                        break
    pooled.sort(key=lambda c: c['score'], reverse=True)
    kept = []
    for c in pooled:
        if not any(c['channel']==x['channel'] and abs((c['start']+c['end'])/2-(x['start']+x['end'])/2)<.25
                   and abs(c['frequencies'][HALF]-x['frequencies'][HALF])<150 for x in kept):
            kept.append(c)
    if truth is not None:
        for key, group in [('slope_top3', pooled), ('dedup', kept), ('global_top3', kept[:3])]:
            best[key] = next((c for c in group if strict(c,truth)), None)
    return kept[:3], best


def label(o, best, cut):
    """Call only on final misses. A cheaper score is never blamed if an eligible peak existed."""
    above = lambda key: best[key] is not None and best[key]['score'] > cut
    if above('global_top3'):
        return 'C_slots'
    if above('dedup'):
        return 'C_global_top3'
    if above('slope_top3'):
        return 'C_dedup'
    if above('local_peak'):
        return 'C_per_slope_top3'
    if above('dense'):
        return 'B_peak_position'
    if max(o['true_score'], o['anchored_grid_score']) > cut:
        return 'B_grid'
    return 'A_below_cut'


def same_line(c, other):
    lo, hi = max(c['start'],other['start']), min(c['end'],other['end'])
    if c['channel']!=other['channel'] or hi-lo < .5*min(c['end']-c['start'], other['end']-other['start']):
        return False
    times = np.arange(lo, hi+1e-10, DT)
    dist = abs(np.interp(times,c['times'],c['frequencies'])-np.interp(times,other['times'],other['frequencies']))
    return bool(dist.mean() <= 80)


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


def shifted_truths(truth, seconds=8):
    for axis, deltas in (('hz', (-1000,-600,-300,300,600,1000)), ('s', (-2,2))):
        for v in deltas:
            q = dict(truth)
            for key in (('frequency_start_hz','frequency_end_hz') if axis=='hz' else ('start','end')):
                q[key] += v
            if min(q['frequency_start_hz'],q['frequency_end_hz'])>=150 and max(q['frequency_start_hz'],q['frequency_end_hz'])<=5000 and q['start']>=0 and q['end']<=seconds:
                yield f'{axis}{v:+d}', q
