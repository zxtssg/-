"""Freeze on calibration recordings first; evaluate on disjoint sites without retuning."""
import argparse, hashlib, json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import joblib
import numpy as np
import multimodel_pilot as p
import audit_weak_path as a
import weak_path_oracle as w
import stereo_background_contrast as d
from evaluate_track_unified import unified_match

EXP=Path(__file__).resolve().parent
OUT=EXP/'adaptive_study/stereo_contrast_v1'
ML=('logistic','random_forest','gradient_boosting')
M=('base',*d.VARIANTS,*ML)
FROZEN=OUT/'freeze.json'

def fingerprint():
    files=[Path(__file__),EXP/'STEREO_CONTRAST_V1.md',EXP/'stereo_background_contrast.py',
           EXP/'multimodel_pilot.py',EXP/'audit_weak_path.py',EXP/'weak_path_oracle.py',
           EXP/'check_weak_path_dedup.py',p.TRAIN/'manifest.json',*(p.OUT/(m+'.joblib') for m in ML)]
    return {str(v.relative_to(EXP)):a.sha(v) for v in files}

def analyze(raw,q,shape,models,cuts,own=lambda c:True):
    base,pool,ev,z=d.prepare(raw)
    if pool:
        X=np.array([p.features(c,ev,z) for c in pool])
        for m in ML:
            for c,v in zip(pool,models[m].predict_proba(X)[:,1]):
                c['scores'][m]=float(v)
    slots=3-len(base)
    if cuts is None:
        return [c['scores'] for c in pool if slots and not c['duplicate']]
    def match(c,track):
        if q is None:return False
        if shape.startswith('chirp'):return track and bool(w.strict(c,q))
        return unified_match(c,q,shape,track)
    bh=any(match(c,k!='old') for k,c in base)
    base_owned=sum(own(c) for _,c in base)
    out={'base':dict(hit=bh,n=int(base_owned))}
    for m in M[1:]:
        add=d.select(pool,slots,cuts[m],m)
        out[m]=dict(hit=bh or any(match(c,True) for c in add),n=int(base_owned+sum(own(c) for c in add)))
        assert out[m]['n']<=3 and (not bh or out[m]['hit'])
    return dict(outputs=out,slots=slots,candidates=[dict(**w.brief(c),parts=c['evidence'],scores=c['scores'],
                duplicate=c['duplicate'],match=match(c,True)) for c in pool])

def worker(arg):
    item,cuts=arg
    models={m:joblib.load(p.OUT/(m+'.joblib')) for m in ML}
    path=p.TRAIN/item['file'];assert a.sha(path)==item['sha256']
    audio=a.audio_from_file(path);secs=len(audio)/w.RATE; bg=[]
    for off,lo,hi in a.windows(secs):
        i=int(round(off*w.RATE)); clip=audio[i:i+8*w.RATE]
        pcm=(np.clip(clip*(.95/max(abs(clip).max(),1e-12)),-.98,.98)*32767).astype('<i2')
        b=analyze(a.tr.wav_bytes(pcm),None,'background',models,cuts,lambda c:lo<=off+(c['start']+c['end'])/2<hi)
        bg.append(dict(offset=off,trace=b))
    r=dict(source=item['file'],site=item['location_group'],sha256=item['sha256'],seconds=secs,bg=bg,signals=[])
    if cuts is not None:
        x=audio[:8*w.RATE]
        rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f"isd-stage1-v1:{item['sha256']}:0".encode()).digest()[:8],'big'))
        freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
        def record(raw,q,sh,snr,speed=None,direction=None):
            r['signals'].append(dict(shape=sh,snr=snr,speed=speed,direction=direction,truth=q,
                                **analyze(raw,q,sh,models,cuts)))
        for snr in (-25.,-20.,-15.):
            for speed in (270.,710.):
                for direction in (1,-1):
                    raw,q=p.generate(x,'none',freq,start,ch,speed,direction,snr)
                    record(raw,q,'chirp',snr,speed,direction)
                    if (snr,speed,direction)==(-25.,710.,1):
                        wave,_=a.det.read_audio(raw);pcm=np.rint(wave*32768).astype(float)
                        noise=a.paired_pcm(x,start,ch,speed,direction,q,'none',wave)
                        pcm[:,1-ch]+=.5*(pcm[:,ch]-noise[:,ch])
                        scale=min(1.,32766./max(abs(pcm).max(),1.))
                        record(a.tr.wav_bytes(np.rint(pcm*scale).astype('<i2')),q,'chirp_bleed',snr,speed,direction)
        for sh in ('tone','pulse_train'):
            raw,q=p.build_at_snr(x,sh,'none',freq,start,ch,-25.)
            record(raw,q,sh,-25.)
    print('DONE',item['file'],len(bg),len(r['signals']),flush=True)
    return r

def main(mode):
    a.verify()
    items=a.read(p.TRAIN/'manifest.json')['files']
    cal=[x for x in items if x['split']=='validation'];test=[x for x in items if x['split']=='test']
    for key in ('sha256','location_group'):
        assert {x[key] for x in test}.isdisjoint(x[key] for x in items if x['split']!='test')
    assert len(cal)==8 and len(test)==18
    if mode=='calibrate':
        if FROZEN.exists():raise FileExistsError(FROZEN)
        cuts=None; use=cal
    else:
        frozen=a.read(FROZEN);assert frozen['hashes']==fingerprint()
        cuts=frozen['thresholds'];use=test
    with ProcessPoolExecutor(max_workers=3) as pool: rows=list(pool.map(worker,[(x,cuts) for x in use]))
    if mode=='calibrate':
        cand=[s for r in rows for b in r['bg'] for s in b['trace']]
        cuts={m:max(s[m] for s in cand) for m in M[1:]}
        a.save(FROZEN,dict(hashes=fingerprint(),thresholds=cuts,calibration=rows,
                            evaluation_files=[(x['file'],x['sha256']) for x in test]))
        print('FROZEN',len(cand),cuts,flush=True);return
    trace=OUT/'paired_replay.json';a.save(trace,dict(freeze_hash=a.sha(FROZEN),rows=rows))
    summary={}
    for m in M:
        entry={}
        for sh,snr in [('chirp',-25),('chirp',-20),('chirp',-15),('chirp_bleed',-25),('tone',-25),('pulse_train',-25)]:
            v=[s for r in rows for s in r['signals'] if (s['shape'],s['snr'])==(sh,snr)]
            entry[f'{sh}_{snr}']=dict(n=len(v),hits=sum(s['outputs'][m]['hit'] for s in v),
                 gained=sum(s['outputs'][m]['hit'] and not s['outputs']['base']['hit'] for s in v),
                 lost=sum(s['outputs']['base']['hit'] and not s['outputs'][m]['hit'] for s in v),
                 alerts=sum(s['outputs'][m]['n'] for s in v))
        entry['bg']=sum(b['trace']['outputs'][m]['n'] for r in rows for b in r['bg'])
        entry['per_hour']=entry['bg']*3600/sum(r['seconds'] for r in rows)
        summary[m]=entry
    per=[]
    for r in rows:
        sig=[s for s in r['signals'] if (s['shape'],s['snr'])==('chirp',-25)]
        per.append(dict(source=r['source'],site=r['site'],seconds=r['seconds'],n=len(sig),
                        delta_hits=sum(int(s['outputs']['full']['hit'])-int(s['outputs']['base']['hit']) for s in sig),
                        delta_bg=sum(b['trace']['outputs']['full']['n']-b['trace']['outputs']['base']['n'] for b in r['bg'])))
    idx=np.random.default_rng(23).integers(0,len(per),(10000,len(per)))
    def ci(key,den,scale):
        a1=np.array([r[key] for r in per]);a2=np.array([r[den] for r in per])
        return np.percentile(scale*a1[idx].sum(axis=1)/a2[idx].sum(axis=1),[2.5,97.5]).tolist()
    success=(summary['full']['chirp_-25']['gained']>0 and summary['full']['bg']<=summary['base']['bg']
             and not any(summary['full'][k]['lost'] for k in ('tone_-25','pulse_train_-25')))
    a.save(OUT/'results.json',dict(summary=summary,recordings=per,seconds=sum(r['seconds'] for r in rows),
           success=success,weak_delta_pp_ci=ci('delta_hits','n',100),bg_delta_rate_ci=ci('delta_bg','seconds',3600),
           replay_hash=a.sha(trace),freeze_hash=a.sha(FROZEN)))
    print('RESULT',[(m,summary[m]['chirp_-25']['hits'],summary[m]['bg']) for m in M],success,flush=True)

if __name__=='__main__':
    pa=argparse.ArgumentParser();pa.add_argument('mode',choices=['calibrate','evaluate'])
    main(pa.parse_args().mode)
