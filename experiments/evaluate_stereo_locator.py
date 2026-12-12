"""Deterministic synthetic blind comparison; saves aggregate and per-case JSON.

Dev seeds 1000-1079 calibrate false-alarm thresholds. Seeds 5000-5079 were
inspected during development, so the final held-out seeds are 15000-15079.
This is a controlled synthetic experiment, not real-world accuracy.
"""
from __future__ import annotations
import io
import json
import sys
import time
import wave
from pathlib import Path
import numpy as np
from scipy import ndimage, signal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from stereo_locator import locate

RATE = 22050

def sample(seed: int):
    rng = np.random.default_rng(seed)
    n = RATE * 8
    t = np.arange(n) / RATE
    noise = rng.uniform(.002, .009)
    common = rng.normal(0, noise, n)
    x = np.column_stack([common + rng.normal(0, noise * .4, n), common + rng.normal(0, noise * .4, n)])
    # Shared louder tonal distractions and transients; distinct random seeds per split.
    for _ in range(2):
        f = rng.uniform(250, 4600); start = rng.uniform(.2, 5.7); duration = rng.uniform(.4, 1.7)
        envelope = np.clip(np.minimum((t-start)/.08, (start+duration-t)/.08), 0, 1)
        x += (rng.uniform(.02, .10) * envelope * np.sin(2*np.pi*f*t))[:, None]
    truth = None
    if seed % 2 == 0:
        start = rng.uniform(.6, 5.7); duration = rng.uniform(.5, 1.6); frequency = rng.uniform(350, 4500)
        channel = int(rng.integers(0, 2)); amp = rng.uniform(.004, .02)
        envelope = np.clip(np.minimum((t-start)/.08, (start+duration-t)/.08), 0, 1)
        x[:, channel] += amp * envelope * np.sin(2*np.pi*frequency*t)
        truth = {'start': start, 'end': start+duration, 'frequency_hz': frequency, 'channel': ('left', 'right')[channel]}
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1)*32767).astype('<i2').tobytes())
    return out.getvalue(), truth

def baseline(raw):
    with wave.open(io.BytesIO(raw), 'rb') as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').reshape(-1,2).astype(float).T / 32768
    f, ts, z = signal.stft(x, RATE, nperseg=2048, noverlap=1024, boundary=None)
    mag = np.abs(z); power = mag.max(axis=0)
    # Local maxima ranked by peak amplitude across the same full recording.
    mask = (power == ndimage.maximum_filter(power, size=(9,9))) & (f[:,None] >= 150) & (f[:,None] <= 5000)
    fi, ti = np.where(mask); order = np.argsort(power[fi,ti])[::-1]
    results=[]
    for i in order:
        hz=float(f[fi[i]]); midpoint=float(ts[ti[i]])
        if any(abs(hz-r['frequency_hz'])<100 and abs(midpoint-r['midpoint'])<.5 for r in results): continue
        results.append({'start':midpoint-1024/RATE, 'end':midpoint+1024/RATE,'midpoint':midpoint,
                        'frequency_hz':hz,'channel':('left','right')[int(mag[1,fi[i],ti[i]]>mag[0,fi[i],ti[i]])],
                        'score':float(power[fi[i],ti[i]])})
        if len(results)==3: break
    return results

def hit(candidate, truth):
    return (candidate['channel']==truth['channel'] and abs(candidate['frequency_hz']-truth['frequency_hz'])<=45 and
            candidate['end']>=truth['start'] and candidate['start']<=truth['end'])

def collect(start):
    rows=[]
    for seed in range(start,start+80):
        raw,truth=sample(seed); a=time.perf_counter(); cpu=time.process_time(); ours=locate(raw)['candidates']; ours_cpu=time.process_time()-cpu; ours_sec=time.perf_counter()-a
        a=time.perf_counter(); cpu=time.process_time(); base=baseline(raw); base_cpu=time.process_time()-cpu; base_sec=time.perf_counter()-a
        a=time.perf_counter(); cpu=time.process_time(); ablation=locate(raw,use_channel_difference=False)['candidates']; ablation_cpu=time.process_time()-cpu; ablation_sec=time.perf_counter()-a
        rows.append({'seed':seed,'truth':truth,'proposed':ours,'baseline':base,'ablation':ablation,
                     'proposed_seconds':ours_sec,'baseline_seconds':base_sec,'ablation_seconds':ablation_sec,
                     'proposed_cpu_seconds':ours_cpu,'baseline_cpu_seconds':base_cpu,'ablation_cpu_seconds':ablation_cpu})
    return rows

def threshold(rows, method):
    values=sorted(max((p['score'] for p in row[method]),default=0) for row in rows if row['truth'] is None)
    # Strict > threshold, deterministic nearest-rank limit 10% on the dev negatives.
    return values[int(np.ceil(len(values)*.9))-1]

def summary(rows, method, cutoff):
    pos=[r for r in rows if r['truth'] is not None]; neg=[r for r in rows if r['truth'] is None]
    def accepted(r): return [c for c in r[method] if c['score']>cutoff]
    successes=[r for r in pos if any(hit(c,r['truth']) for c in accepted(r))]
    errors=[]
    for r in successes:
        c=next(c for c in accepted(r) if hit(c,r['truth']))
        errors.append(abs(c['start']-r['truth']['start']))
    return {'positives':len(pos),'negatives':len(neg),'threshold':cutoff,'top3_hits':len(successes),
            'top3_recall':len(successes)/len(pos),'false_positive_recordings':sum(bool(accepted(r)) for r in neg),
            'false_positive_rate':sum(bool(accepted(r)) for r in neg)/len(neg),
            'median_start_error_s':float(np.median(errors)) if errors else None,
            'median_wall_seconds':float(np.median([r[method+'_seconds'] for r in rows])),
            'median_cpu_seconds':float(np.median([r[method+'_cpu_seconds'] for r in rows]))}

if __name__ == '__main__':
    dev=collect(1000); test=collect(15000)
    result={'dataset':'synthetic stereo, 8s/22050 Hz; dev seeds 1000-1079, held-out 15000-15079',
            'decision':'strict score > 90th percentile of development negative recordings',
            'match':'same channel, frequency within 45 Hz, overlapping labelled time interval',
            'limitations':'synthetic only; correlated backgrounds; not a real-world accuracy claim',
            'development':{},'held_out':{},'test_cases':test}
    for method in ('baseline','proposed','ablation'):
        cutoff=threshold(dev,method)
        result['development'][method]=summary(dev,method,cutoff)
        result['held_out'][method]=summary(test,method,cutoff)
    # A separate stress scenario: the same kind of one-sided tone is labelled
    # irrelevant interference. The algorithm has no semantic way to tell it
    # from the inserted target; measure and expose that limitation explicitly.
    stress=[]
    for seed in range(9000,9040,2):
        raw,truth=sample(seed)
        candidates=locate(raw)['candidates']
        stress.append({'seed':seed,'interference':truth,'candidates':candidates})
    cutoff=result['development']['proposed']['threshold']
    false_alarms=sum(any(c['score']>cutoff for c in row['candidates']) for row in stress)
    result['unilateral_interference_stress']={'cases':len(stress),'alarms':false_alarms,
        'alarm_rate':false_alarms/len(stress),'note':'one-sided tones are unrelated interference in this scenario', 'case_details':stress}
    path=ROOT/'experiments'/'stereo_locator_evaluation.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'development':result['development'],'held_out':result['held_out'],
                      'unilateral_interference_stress':{'cases':len(stress),'alarms':false_alarms}},ensure_ascii=False,indent=2))
    print('SAVED',path)
