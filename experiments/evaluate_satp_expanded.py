"""Expanded SATP evaluation. Original source and previous result files stay intact."""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
import stereo_locator
import stereo_locator_v2
import stereo_locator_v2_fusion
from evaluate_stereo_locator import baseline
from evaluate_real_stereo import DATA, RATE, audio_from_file, make_wav, hit


def add_target(background, source, offset, level):
    seed=int.from_bytes(hashlib.sha256(f'{source}:{offset}:{level}:expanded-v1'.encode()).digest()[:4],'big')
    rng=np.random.default_rng(seed)
    x=background.copy();t=np.arange(len(x))/RATE
    start=float(rng.uniform(1,5.7));duration=float(rng.uniform(.65,1.5))
    hz=float(rng.uniform(350,4500));channel=int(rng.integers(0,2))
    rms=float(np.sqrt(np.mean(x*x)))
    factor={'weak':.06,'medium':.18,'strong':.42}[level]
    amp=max(.0005,min(.04,rms*factor))
    envelope=np.clip(np.minimum((t-start)/.08,(start+duration-t)/.08),0,1)
    x[:,channel]+=amp*envelope*np.sin(2*np.pi*hz*t)
    return x, {'start':start,'end':start+duration,'frequency_hz':hz,
               'channel':('left','right')[channel],'amplitude':amp,'level':level}


def run(split,variant,manifest_path=None):
    manifest_path=manifest_path or DATA/'manifest_expanded.json'
    metadata=json.loads(manifest_path.read_text(encoding='utf8'))
    sources=[x for x in metadata['files'] if x['split']==split]
    if not sources: raise ValueError('No source recordings selected')
    rows=[]
    for source in sources:
        p=DATA/source['file']
        if hashlib.sha256(p.read_bytes()).hexdigest()!=source['sha256']:
            raise ValueError('Hash mismatch: '+p.name)
        samples=audio_from_file(p)
        for offset in (0,9,18):
            clip=samples[offset*RATE:(offset+8)*RATE]
            if len(clip)!=8*RATE: raise ValueError('Recording too short: '+p.name)
            for level in ('weak','medium','strong'):
                x,truth=add_target(clip,p.stem,offset,level)
                for condition in ('none','left_055','right_055'):
                    affected=x.copy()
                    if condition=='left_055':affected[:,0]*=.55
                    if condition=='right_055':affected[:,1]*=.55
                    raw=make_wav(affected);a=time.perf_counter();cpu=time.process_time()
                    if variant=='baseline': result={'candidates':baseline(raw)}
                    elif variant=='v1':result=stereo_locator.locate(raw)
                    elif variant=='v2':result=stereo_locator_v2.locate(raw)
                    elif variant=='fusion':result=stereo_locator_v2_fusion.locate(raw)
                    else:raise ValueError('Unknown variant')
                    rows.append({'source':p.stem,'offset_s':offset,'condition':condition,'level':level,
                                 'truth':truth,'candidates':result['candidates'],
                                 'gain_adjustment':result.get('gain_adjustment'),
                                 'hit':any(hit(c,truth) for c in result['candidates']),
                                 'wall_seconds':time.perf_counter()-a,'cpu_seconds':time.process_time()-cpu})
    summary={}
    for condition in ('none','left_055','right_055'):
        cases=[r for r in rows if r['condition']==condition]
        summary[condition]={'cases':len(cases),'top3_hits':sum(r['hit'] for r in cases),
                            'hit_rate':sum(r['hit'] for r in cases)/len(cases),
                            'per_level':{level:{'cases':sum(r['level']==level for r in cases),
                                                'top3_hits':sum(r['hit'] for r in cases if r['level']==level)}
                                         for level in ('weak','medium','strong')}}
    return {'dataset':'SATP CC-BY-4.0','manifest':str(manifest_path.relative_to(ROOT)),
            'split':split,'variant':variant,'source_files':[x['file'] for x in sources],
            'notes':['Real binaural background, resampled 24-bit WAV; target tone is artificially injected.',
                     'Same deterministic inputs for all variants; source-disjoint split.',
                     'Top-three hit requires correct channel, within 45 Hz, any time overlap.',
                     'Peak baseline always returns up to 3 peaks; no calibrated common alert threshold.',
                     'Clips from a recording are correlated; no real-clue or false-positive claim.'],
            'summary':summary,'median_wall_seconds':float(np.median([r['wall_seconds'] for r in rows])),
            'median_cpu_seconds':float(np.median([r['cpu_seconds'] for r in rows])),'cases':rows}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--split',choices=('development','validation','holdout'),required=True)
    parser.add_argument('--variant',choices=('baseline','v1','v2','fusion'),required=True)
    parser.add_argument('--manifest',default='experiments/datasets/satp/manifest_expanded.json')
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    manifest_path=(ROOT/args.manifest).resolve()
    if ROOT.resolve() not in manifest_path.parents:raise ValueError('Manifest must remain inside project')
    result=run(args.split,args.variant,manifest_path)
    dest=(ROOT/args.output).resolve()
    if ROOT.resolve() not in dest.parents:raise ValueError('Output must remain inside project')
    if dest.exists():raise FileExistsError(f'Output exists; choose a new path: {dest}')
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(result['summary'],ensure_ascii=False,indent=2),flush=True)
    print('OUTPUT',dest,flush=True)
