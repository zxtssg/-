"""One exploratory, fixed-cut, primary-alert-only deduplication comparison."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from scipy import ndimage

import audit_weak_path as a
import weak_path_oracle as w
from evaluate_track_unified import unified_match
from isd_weak_stage1_diagnosis import build_at_snr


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


def choose(f,t,ev,before):
    slots = 3-len(before)
    if slots<=0:
        return []
    existing = [c for kind,c in before if kind!='old']
    pool = []
    for ch in range(2):
        for slope in w.SLOPES:
            score = w.score_map(ev[ch],slope)
            peak = score==ndimage.maximum_filter(score,size=(7,15),mode='nearest')
            ids = np.flatnonzero(peak&(score>0))
            group = []
            for ix in ids[np.argsort(score.ravel()[ids])[::-1]]:
                fi,ti = np.unravel_index(ix,score.shape)
                if score[fi,ti]<=a.CUT_PATH:
                    break
                c = w.candidate(f,t,ch,slope,fi,ti,score[fi,ti])
                if any(redundant(c,b) for b in existing) or any(redundant(c,b) for b in group):
                    continue
                group.append(c)
                if len(group)==3:
                    break
            pool.extend(reversed(group))
    selected = []
    for c in sorted(pool,key=lambda x:x['score'],reverse=True):
        if any((c['channel']==b['channel'] and abs((c['start']+c['end'])/2-(b['start']+b['end'])/2)<.25
                and abs(c['frequencies'][w.HALF]-b['frequencies'][w.HALF])<150) or redundant(c,b) for b in selected):
            continue
        selected.append(c)
        if len(selected)==slots:
            break
    return selected


def case_site(item):
    prior=a.verify()['rows']
    a.helper.DATA=a.DATA/a.SETS[-1]
    source=item['id']
    main=[r for r in a.read(a.OUT/'case_replay.json')['rows'] if r['source']==source]
    lookup={(r['offset'],r['condition'],r['speed'],r['direction']):r for r in main}
    rows=[]
    for off in (0,9,18):
        clip,_,freq,start,ch=a.helper.get_case(item,off)
        for p in (p for p in prior if p['source']==source and p['offset']==off and p['shape']!='background'):
            shape,cond=p['shape'],p['condition']
            chirp=shape=='chirp'
            before,original = p['before_alerts'],p['after_alerts']
            bh,oh = (p['before_sweep_hit'],p['after_sweep_hit']) if chirp else (p['before_general_hit'],p['after_general_hit'])
            key=(off,cond,p['speed'],p['direction'])
            nh,new=bh,before
            if before<3 and (not chirp or any(x['score']>a.CUT_PATH for x in lookup[key]['top'])):
                raw,q=(a.generate(clip,cond,freq,start,ch,p['speed'],p['direction'],-25.) if chirp else
                       build_at_snr(clip,shape,cond,freq,start,ch,-25.))
                wave,_=a.det.read_audio(raw)
                f,t,z=w.spectrum(wave)
                ev=w.whiten(z)
                if chirp or original>before:
                    base=a.guard(raw)
                    assert len(base)==before
                    scored=w.bank(ev,f,t)[0]
                    original_paths=a.added(scored,3-before)
                    assert len(original_paths)==original-before
                    match=(lambda c:w.strict(c,q)) if chirp else (lambda c:unified_match(c,q,shape,True))
                    assert bool(bh or any(match(c) for c in original_paths))==oh
                    paths=choose(f,t,ev,base)
                    new=before+len(paths)
                    nh=bool(bh or any(match(c) for c in paths))
                else:
                    # Largest score necessarily survives the reference peak/rank ladder.
                    top=w.bank(ev,f,t)[0]
                    assert not any(c['score']>a.CUT_PATH for c in top)
            rows.append(dict(source=source,offset=off,condition=cond,speed=p['speed'],direction=p['direction'],shape=shape,
                             base_hit=bh,original_hit=oh,merged_hit=nh,base_alerts=before,
                             original_alerts=original,merged_alerts=new))
    print('DEDUP_CASE_SITE',source,len(rows),flush=True)
    return rows


def background():
    rows=[]
    probes=[]
    for r in a.read(a.OUT/'background_replay.json')['rows']:
        ds=r['dataset']
        item=next(x for x in a.read(a.DATA/ds/'manifest.json')['files'] if x['id']==r['source'])
        total=0
        audio=None
        for b in r['blocks']:
            total+=b['base_owned']
            if b['existing_slots_used']>=3 or not any(c['score']>a.CUT_PATH for c in b['path_candidates']):
                continue
            if audio is None:
                p=a.DATA/ds/item['file']
                assert a.sha(p)==r['sha256']
                audio=a.audio_from_file(p)
            off,lo,hi=b['offset'],*b['owned']
            k=int(round(off*w.RATE))
            clip=audio[k:k+8*w.RATE]
            pcm=(np.clip(clip*(.95/max(abs(clip).max(),1e-12)),-.98,.98)*32767).astype('<i2')
            base=a.guard(a.tr.wav_bytes(pcm))
            assert len(base)==b['existing_slots_used']
            f,t,z=w.spectrum(pcm.astype(float)/32768)
            ev=w.whiten(z)
            own=lambda c:lo<=off+(c['start']+c['end'])/2<hi
            old_add=a.added(w.bank(ev,f,t)[0],3-len(base))
            for c in old_add:
                if own(c):
                    probes.append(dict(source=r['source'],offset=off,**w.brief(c),**w.supported(ev,z,c)))
            total+=sum(own(c) for c in choose(f,t,ev,base))
        rows.append(dict(source=r['source'],seconds=r['seconds'],base=r['counts']['before'],
                         original=r['counts'][str(a.CUT_PATH)],merged=total))
    assert len(probes)==sum(r['original']-r['base'] for r in rows)
    return rows,probes


def main():
    protocol=a.ROOT/'experiments/WEAK_PATH_DEDUP_CHECK.md'
    a.verify()
    items=a.read(a.DATA/a.SETS[-1]/'manifest.json')['files']
    with ProcessPoolExecutor(max_workers=3) as pool:
        parts=list(pool.map(case_site,items))
    rows=[r for part in parts for r in part]
    bg,probes=background()
    summary={}
    for shape in ('chirp','tone','pulse_train'):
        rs=[r for r in rows if r['shape']==shape]
        result=dict(n=len(rs),**{k:sum(r[k] for r in rs) for k in
            ('base_hit','original_hit','merged_hit','base_alerts','original_alerts','merged_alerts')})
        result.update(gained_vs_original=sum(not r['original_hit'] and r['merged_hit'] for r in rs),
                      lost_vs_original=sum(r['original_hit'] and not r['merged_hit'] for r in rs))
        summary[shape]=result
    hs=sum(r['seconds'] for r in bg)/3600
    summary['background']=dict(hours=hs,**{k:sum(r[k] for r in bg) for k in ('base','original','merged')})
    assert (summary['chirp']['n'],summary['tone']['n'],summary['pulse_train']['n'],len(bg))==(432,54,54,21)
    a.save(a.OUT/'dedup_check.json',dict(protocol_sha256=a.sha(protocol),audit_summary_sha256=a.sha(a.OUT/'summary.json'),
           summary=summary,rows=rows,recordings=bg,background_path_evidence=probes))
    print('DEDUP_RESULT',summary,flush=True)


if __name__=='__main__':
    main()
