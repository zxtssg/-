"""Evaluate on source-disjoint real binaural backgrounds + known injected tones.

Natural audio is not labelled for the game's concept of a clue. Its candidate
rate is a trigger rate, NOT a false-positive rate. Injected tones are synthetic.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))
import stereo_locator
import stereo_locator_v2
from evaluate_stereo_locator import baseline

DATA = ROOT/'experiments'/'datasets'/'satp'
RATE = 22050


def audio_from_file(path):
    rate, samples=wavfile.read(path)
    if samples.ndim!=2 or samples.shape[1]!=2 or not np.issubdtype(samples.dtype,np.signedinteger):
        raise ValueError(f'Expected integer stereo WAV: {path.name} {samples.shape} {samples.dtype}')
    # scipy returns 24-bit PCM left-justified in int32.
    x=samples.astype(np.float64)/float(1 << (np.iinfo(samples.dtype).bits-1))
    from math import gcd
    d=gcd(rate,RATE)
    return signal.resample_poly(x,RATE//d,rate//d,axis=0)


def make_wav(x):
    peak=float(np.max(np.abs(x)))
    if peak>.98: x=x*(.98/peak)
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(RATE)
        w.writeframes((np.clip(x,-1,1)*32767).astype('<i2').tobytes())
    return out.getvalue()


def injected(background, seed):
    rng=np.random.default_rng(seed)
    x=background.copy(); t=np.arange(len(x))/RATE
    start=float(rng.uniform(1,5.7)); duration=float(rng.uniform(.65,1.5))
    hz=float(rng.uniform(350,4500)); channel=int(rng.integers(0,2))
    rms=float(np.sqrt(np.mean(x*x)))
    amplitude=max(.0015,min(.03,rms*float(rng.uniform(.12,.35))))
    envelope=np.clip(np.minimum((t-start)/.08,(start+duration-t)/.08),0,1)
    x[:,channel]+=amplitude*envelope*np.sin(2*np.pi*hz*t)
    return x, {'start':start,'end':start+duration,'frequency_hz':hz,
               'channel':('left','right')[channel], 'amplitude':amplitude}


def hit(c,t):
    return (c['channel']==t['channel'] and abs(c['frequency_hz']-t['frequency_hz'])<=45
            and c['end']>=t['start'] and c['start']<=t['end'])


def run(split, variant):
    metadata=json.loads((DATA/'manifest.json').read_text(encoding='utf8'))
    sources=[x for x in metadata['files'] if x['split']==split]
    if not sources: raise ValueError('No source recordings selected')
    rows=[]
    for source in sources:
        p=DATA/source['file'];actual=hashlib.sha256(p.read_bytes()).hexdigest()
        if actual!=source['sha256']:raise ValueError(f'Hash mismatch: {p}')
        samples=audio_from_file(p)
        for offset in (0,9,18):
            clip=samples[offset*RATE:(offset+8)*RATE]
            if len(clip)!=8*RATE: raise ValueError(f'Recording too short: {p}')
            seed=int.from_bytes(hashlib.sha256(f'{p.stem}:{offset}'.encode()).digest()[:4],'big')
            tone,truth=injected(clip,seed)
            for kind in ('natural','natural_right_attenuated','natural_left_attenuated',
                         'injected','injected_right_attenuated','injected_left_attenuated'):
                x=clip.copy() if kind.startswith('natural') else tone.copy()
                if kind.endswith('right_attenuated'):x[:,1]*=.55
                if kind.endswith('left_attenuated'):x[:,0]*=.55
                a=time.perf_counter(); raw=make_wav(x)
                if variant=='baseline': result={'candidates':baseline(raw)}
                else: result=(stereo_locator_v2.locate if variant=='v2' else stereo_locator.locate)(raw)
                elapsed=time.perf_counter()-a
                rows.append({'source':p.stem,'offset_s':offset,'case':kind,'truth':None if kind.startswith('natural') else truth,
                             'candidates':result['candidates'],'elapsed_s':elapsed})
    summary={}
    for kind in ('natural','natural_right_attenuated','natural_left_attenuated',
                 'injected','injected_right_attenuated','injected_left_attenuated'):
        subset=[r for r in rows if r['case']==kind]
        row={'cases':len(subset),'candidate_present':sum(bool(r['candidates']) for r in subset)}
        if not kind.startswith('natural'):
            row['top3_hit']=sum(any(hit(c,r['truth']) for c in r['candidates']) for r in subset)
        summary[kind]=row
    output={'dataset':'SATP CC-BY-4.0','split':split,'variant':variant,
            'source_files':[r['file'] for r in sources],
            'notes':['Real 24-bit binaural backgrounds resampled to 22050 Hz and converted to 16-bit PCM.',
                     'Injected targets are synthetic; natural audio has no clue labels.',
                     'Natural candidate rate is not a false-positive rate; at most 3 candidates.',
                     'The peak-amplitude baseline always returns up to three peaks; no common alert threshold is applied.',
                     'Hit requires same channel, within 45 Hz and any time overlap.'],
            'summary':summary,'cases':rows}
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--split',choices=('development','validation','holdout'),required=True)
    parser.add_argument('--variant',choices=('baseline','v1','v2'),default='v1')
    parser.add_argument('--output',required=True,help='Project-relative JSON output')
    args=parser.parse_args()
    result=run(args.split,args.variant)
    path=(ROOT/args.output).resolve()
    if ROOT.resolve() not in path.parents:raise ValueError('Output must remain inside project')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(result['summary'],ensure_ascii=False,indent=2))
    print('OUTPUT',path)
