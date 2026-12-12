"""Experimental stereo background-contrast trajectory detector. No truth or recording ID at inference."""
import numpy as np
from scipy.ndimage import maximum_filter
import stereo_track_core as w
from stereo_track_core import redundant

GRID=tuple(sorted(set(w.SLOPES)|{s*d for s in (200.,400.,800.,1200.) for d in (-1,1)}))
VARIANTS=('energy','no_stereo','no_continuity','no_competitors','full')


def fine_candidates(f,t,ev):
    """Frozen fine bank and same per-slope/global limits as the preceding comparison."""
    pooled=[]
    for ch in (0,1):
        for slope in GRID:
            s=w.score_map(ev[ch],slope)
            idx=np.flatnonzero((s==maximum_filter(s,size=(7,15),mode='nearest')) & (s>0))
            for i in idx[np.argsort(s.ravel()[idx])[-3:]]:
                fi,ti=np.unravel_index(i,s.shape)
                pooled.append(w.candidate(f,t,ch,slope,fi,ti,s[fi,ti]))
    top=[]
    for c in sorted(pooled,key=lambda x:x['score'],reverse=True):
        if any(c['channel']==b['channel'] and abs((c['start']+c['end']-b['start']-b['end'])/2)<.25
               and abs(c['frequencies'][w.HALF]-b['frequencies'][w.HALF])<150 for b in top):
            continue
        top.append(c)
        if len(top)==3: break
    return top


def evidence(c,ev,z):
    """Double difference: on-ridge vs flanks, then selected ear vs opposite ear."""
    ch=w.CH.index(c['channel']);fi=c['fi'];ti=c['ti']
    b=fi+np.array(w.shifts(c['slope_hz_s'])); t=ti+w.K
    # Each tube uses the same 3-bin width. Omit out-of-band parallel tracks.
    def tube(centres):
        idx=np.clip(centres[:,None]+np.arange(-1,2),0,z.shape[1]-1)
        return np.mean(abs(z[:,idx,t[:,None]])**2,axis=-1)
    target=tube(b)
    offsets=[d for d in (-8,-5,5,8) if b.min()+d>=1 and b.max()+d<z.shape[1]-1]
    flanks=np.stack([tube(b+d) for d in offsets])
    level=lambda x:10*np.log10(x+1e-16)
    # Compare each 11-frame section to its strongest parallel alternative.
    blocks=lambda x:x.reshape(*x.shape[:-1],5,11).mean(axis=-1)
    margin=level(blocks(target))-level(blocks(flanks).max(axis=0))
    robust=lambda x:float(np.quantile(np.clip(x,-18,18),.25))
    lateral=robust(margin[ch]-margin[1-ch])
    parallel=robust(margin[ch])
    flat=max(tube(np.full_like(b,k))[ch].mean() for k in (b[0],fi,b[-1]))
    movement=float(np.clip(level(target[ch].mean())-level(flat),-18,18))
    sup=w.supported(ev,z,c)
    continuity=float(sup['peak_support_fraction']-sup['longest_unsupported_frames']/len(t))
    energy=float(c['score']/w.DEN)
    return dict(energy=energy,stereo=lateral,parallel=parallel,flat_margin=movement,continuity=continuity)


def scores(v):
    e=v['energy']; s=.75*v['stereo']; k=4*v['continuity']; b=.5*(v['parallel']+v['flat_margin'])
    return dict(energy=e,no_stereo=e+k+b,no_continuity=e+s+b,no_competitors=e+s+k,full=e+s+k+b)


def prepare(raw):
    import audit_weak_path as a
    base=a.guard(raw)
    wave,_=a.det.read_audio(raw);f,t,z=w.spectrum(wave);ev=w.whiten(z)
    pool=fine_candidates(f,t,ev)
    for c in pool:
        c['evidence']=evidence(c,ev,z);c['scores']=scores(c['evidence'])
        c['duplicate']=any(redundant(c,old) for kind,old in base if kind!='old')
    return base,pool,ev,z


def select(pool,slots,cut,mode='full'):
    """Fill free positions only; strict comparison, stable rank, suppress redundant tracks."""
    if slots<=0:return []
    added=[]
    for c in sorted(pool,key=lambda c:c['scores'][mode],reverse=True):
        if c['scores'][mode]<=cut:break
        if c['duplicate'] or any(redundant(c,old) for old in added):continue
        added.append(c)
        if len(added)==slots:break
    return added


def detect(raw,cut):
    base,pool,_,_=prepare(raw)
    return base+[('stereo_contrast',c) for c in select(pool,3-len(base),cut)]

# Offline-only targeted candidate/ranker experiment. Original v1 remains intact.
FEATURE_NAMES=('energy','stereo','parallel','flat_margin','continuity')

def expanded_candidates(f,t,ev,per_slope=8,limit=30):
    """Fixed wider pool, ranked by pre-existing path energy; no truth input."""
    if per_slope!=8 or limit!=30:raise ValueError('frozen search configuration only')
    pooled=[]
    for ch in (0,1):
        for slope in GRID:
            sm=w.score_map(ev[ch],slope)
            idx=np.flatnonzero((sm==maximum_filter(sm,size=(7,15),mode='nearest')) & (sm>0))
            for ix in idx[np.argsort(sm.ravel()[idx])[-per_slope:]]:
                fi,ti=np.unravel_index(ix,sm.shape)
                pooled.append(w.candidate(f,t,ch,slope,fi,ti,sm[fi,ti]))
    chosen=[]
    for c in sorted(pooled,key=lambda x:x['score'],reverse=True):
        if any(c['channel']==b['channel'] and abs((c['start']+c['end']-b['start']-b['end'])/2)<.25
               and abs(c['frequencies'][w.HALF]-b['frequencies'][w.HALF])<150 for b in chosen):continue
        chosen.append(c)
        if len(chosen)==limit:break
    return chosen


def ranker_features(c):
    """Only measured signal attributes; never audio identity or target truth."""
    return [float(c['evidence'][k]) for k in FEATURE_NAMES]


def add_learned_scores(pool,model):
    if not pool:return pool
    probs=model.predict_proba(np.asarray([ranker_features(c) for c in pool],dtype=float))[:,1]
    for c,score in zip(pool,probs):c['learned_score']=float(score)
    return pool


def eligible_extra(base,base_added,c):
    old_tracks=[old for kind,old in base if kind!='old']+list(base_added)
    return not any(redundant(c,old) for old in old_tracks)


def select_extra(base,base_added,pool,cut):
    """Never remove or replace guard or v1 alerts; fill remaining slots only."""
    slots=3-len(base)-len(base_added)
    if slots<=0:return []
    result=[]
    for c in sorted(pool,key=lambda v:v['learned_score'],reverse=True):
        if c['learned_score']<=cut:break
        if not eligible_extra(base,base_added,c) or any(redundant(c,x) for x in result):continue
        result.append(c)
        if len(result)>=slots:break
    return result
