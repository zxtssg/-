"""Paired replay of an internal shortlist, with separate calibration and evaluation stages."""
import argparse
import hashlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
import evaluate_stereo_contrast_v1 as orig
import top10_stereo_contrast as new
from evaluate_track_unified import unified_match

a,w,p=orig.a,orig.w,orig.p
OUT=orig.EXP/'adaptive_study/top10_contrast_v1'
ARMS=('old3','ten_fixed','ten_budget')


def inputs():
    return {x.name:a.sha(x) for x in [Path(__file__),Path(new.__file__),orig.EXP/'TOP10_CONTRAST_PROTOCOL.md',
                                      orig.FROZEN,orig.OUT/'paired_replay.json',orig.OUT/'results.json']}


def trace(raw,truth,shape,cuts,own=lambda c:True):
    base,pool=new.prepare(raw); slots=3-len(base)
    if cuts is None:
        return {'free':slots,'scores':[c['scores']['full'] if not c['duplicate'] else None for c in pool]}
    match=lambda c,k: bool(truth and ((k!='old' and w.strict(c,truth)) if shape.startswith('chirp') else
                                       unified_match(c,truth,shape,k!='old')))
    bh=any(match(c,k) for k,c in base)
    matches=[match(c,'path') for c in pool]
    records=[]
    for i,c in enumerate(pool):
        records.append(dict(**w.brief(c),rank=i+1,full=c['scores']['full'],match=matches[i],duplicate=c['duplicate']))
    out={}
    for arm,limit,cut in [('old3',3,cuts['old3']),('ten_fixed',10,cuts['old3']),('ten_budget',10,cuts['ten'])]:
        chosen=new.render(base,pool,limit,cut)
        ids={id(c) for c in chosen}
        out[arm]=dict(hit=bh or any(match(c,'path') for c in chosen),
                      n=sum(own(c) for _,c in base)+sum(own(c) for c in chosen),
                      shown=len(base)+len(chosen),ranks=[i+1 for i,c in enumerate(pool) if id(c) in ids])
        assert out[arm]['shown']<=3
    return dict(base_hit=bh,slots=slots,candidates=records,outputs=out)


def calc(arg):
    item,cuts=arg;src=item['file'];path=p.TRAIN/src;assert a.sha(path)==item['sha256']
    audio=a.audio_from_file(path);seconds=len(audio)/w.RATE
    bg=[];signals=[]
    for off,lo,hi in a.windows(seconds):
        k=int(round(off*w.RATE));v=audio[k:k+8*w.RATE]
        pcm=(np.clip(v*(.95/max(abs(v).max(),1e-12)),-.98,.98)*32767).astype('<i2')
        bg.append(dict(offset=off,**trace(a.tr.wav_bytes(pcm),None,'background',cuts,
                    lambda c:lo<=off+(c['start']+c['end'])/2<hi)))
    if cuts is not None:
        x=audio[:8*w.RATE]
        rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f"isd-stage1-v1:{item['sha256']}:0".encode()).digest()[:8],'big'))
        freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
        def add(raw,q,sh,snr,sp=None,di=None):
            signals.append(dict(shape=sh,snr=snr,speed=sp,direction=di,**trace(raw,q,sh,cuts)))
        for snr in (-25.,-20.,-15.):
            for sp in (270.,710.):
                for di in (1,-1):
                    raw,q=p.generate(x,'none',freq,start,ch,sp,di,snr)
                    add(raw,q,'chirp',snr,sp,di)
                    if (snr,sp,di)==(-25.,710.,1):
                        wave,_=a.det.read_audio(raw);pcm=np.rint(wave*32768).astype(float)
                        noise=a.paired_pcm(x,start,ch,sp,di,q,'none',wave)
                        pcm[:,1-ch]+=.5*(pcm[:,ch]-noise[:,ch]);scale=min(1.,32766./max(abs(pcm).max(),1.))
                        add(a.tr.wav_bytes(np.rint(pcm*scale).astype('<i2')),q,'chirp_bleed',snr,sp,di)
        for sh in ('tone','pulse_train'):
            raw,q=p.build_at_snr(x,sh,'none',freq,start,ch,-25.);add(raw,q,sh,-25.)
    print('REPLAY',src,flush=True)
    return dict(source=src,site=item['location_group'],seconds=seconds,bg=bg,signals=signals)


def key(r):
    return (r['shape'],r['snr'],r['speed'],r['direction'])


def reconcile(s,ref):
    old=ref['candidates'];now=s['candidates'][:3]
    assert len(old)==len(now) and s['slots']==ref['slots']
    for x,y in zip(old,now):
        for k in ('channel','start_s','end_s','center_hz','slope_hz_s','score','duplicate','match'):
            assert x[k]==y[k],(k,x,y)
        assert x['scores']['full']==y['full']
    assert s['base_hit']==ref['outputs']['base']['hit']
    assert all(s['outputs']['old3'][k]==v for k,v in ref['outputs']['full'].items())


def main(mode):
    old=a.read(orig.FROZEN);assert orig.fingerprint()==old['hashes']
    refs=a.read(orig.OUT/'paired_replay.json');assert a.sha(orig.OUT/'paired_replay.json')==a.read(orig.OUT/'results.json')['replay_hash']
    items=a.read(p.TRAIN/'manifest.json')['files'];fp=OUT/'freeze.json'
    cohort={(r['source'],*key(s)) for r in refs['rows'] for s in r['signals']
            if s['shape']=='chirp' and s['snr']==-25 and not s['outputs']['base']['hit']
            and not any(c['match'] for c in s['candidates'])}
    assert len(cohort)==32
    if mode=='calibrate':
        if fp.exists():raise FileExistsError(fp)
        use=[x for x in items if x['split']=='validation'];cuts=None
    else:
        cfg=a.read(fp);assert cfg['inputs']==inputs() and set(tuple(x) for x in cfg['cohort'])==cohort
        cuts=cfg['cuts'];use=[x for x in items if x['split']=='test']
        assert {(r['file'],r['sha256']) for r in use}==set(tuple(x) for x in old['evaluation_files'])
    with ProcessPoolExecutor(max_workers=3) as pool: rows=list(pool.map(calc,[(x,cuts) for x in use]))
    if cuts is None:
        assert {r['source'] for r in rows}=={r['source'] for r in old['calibration']}
        def maximum(n):return max(v for r in rows for b in r['bg'] if b['free'] for v in b['scores'][:n] if v is not None)
        cuts={'old3':maximum(3),'ten':maximum(10)}
        assert cuts['old3']==old['thresholds']['full'] and cuts['ten']>=cuts['old3']
        a.save(fp,dict(inputs=inputs(),cuts=cuts,calibration=rows,cohort=sorted(cohort)))
        print('FROZEN',cuts,flush=True);return
    bysrc={r['source']:r for r in refs['rows']}
    stats={}; target=[];rankhist=Counter()
    for r in rows:
        prev=bysrc[r['source']]
        assert r['seconds']==prev['seconds'] and len(r['bg'])==len(prev['bg']) and len(r['signals'])==len(prev['signals'])
        for b,oldb in zip(r['bg'],prev['bg']):
            assert b['offset']==oldb['offset'];reconcile(b,oldb['trace'])
        for s,olds in zip(r['signals'],prev['signals']):
            assert key(s)==key(olds);reconcile(s,olds)
            if (r['source'],*key(s)) in cohort:
                matches=[c for c in s['candidates'] if c['match']]
                first=matches[0]['rank'] if matches else None
                if first is not None:rankhist[first]+=1;assert first>3
                if not matches:reason='not_in_10'
                elif s['outputs']['ten_budget']['hit']:reason='displayed'
                elif all(c['duplicate'] for c in matches):reason='duplicate_existing'
                elif not any(not c['duplicate'] and c['full']>cuts['ten'] for c in matches):reason='below_threshold'
                elif not s['slots']:reason='full'
                else:reason='ranking_or_dedup'
                target.append(dict(source=r['source'],case=key(s),first_rank=first,reason=reason,
                                   fixed=s['outputs']['ten_fixed']['hit'],budget=s['outputs']['ten_budget']['hit']))
    assert len(target)==32
    for arm in ARMS:
        out={}; bg=sum(b['outputs'][arm]['n'] for r in rows for b in r['bg'])
        for sh,snr in [('chirp',-25),('chirp',-20),('chirp',-15),('chirp_bleed',-25),('tone',-25),('pulse_train',-25)]:
            v=[s for r in rows for s in r['signals'] if (s['shape'],s['snr'])==(sh,snr)]
            out[f'{sh}_{snr}']=dict(n=len(v),candidate_hits=sum(any(c['match'] for c in s['candidates'][:3 if arm=='old3' else 10]) for s in v),
                hits=sum(s['outputs'][arm]['hit'] for s in v),alerts=sum(s['outputs'][arm]['n'] for s in v),
                gained=sum(s['outputs'][arm]['hit'] and not s['outputs']['old3']['hit'] for s in v),
                lost=sum(not s['outputs'][arm]['hit'] and s['outputs']['old3']['hit'] for s in v))
        stats[arm]=dict(shapes=out,background=bg,per_hour=bg*3600/sum(r['seconds'] for r in rows))
    replay=OUT/'paired_replay.json';a.save(replay,dict(freeze_hash=a.sha(fp),rows=rows))
    result=dict(cuts=cuts,summary=stats,cohort_size=len(target),entered=sum(rankhist.values()),first_ranks=dict(rankhist),
          reasons=dict(Counter(t['reason'] for t in target)),cohort_hits_fixed=sum(t['fixed'] for t in target),
          cohort_hits_budget=sum(t['budget'] for t in target),cohort=target,seconds=sum(r['seconds'] for r in rows),
          replay_sha256=a.sha(replay),freeze_sha256=a.sha(fp))
    a.save(OUT/'results.json',result)
    print('RESULT',cuts,result['reasons'],[(k,v['shapes']['chirp_-25'],v['background']) for k,v in stats.items()],flush=True)


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('mode',choices=['calibrate','evaluate'])
    main(ap.parse_args().mode)
