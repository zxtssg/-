import numpy as np
import stereo_track_runtime as rt
from . import feature, tone_bank, scale_bank, rank_features as balanced_features, expanded_generator as balanced_gen, stereo_residual_bank40 as weak90_bank, stereo_residual_bank20 as weak90_fine_bank, long_features as weak90_features

def add(raw,events,model,cut):
    if len(events)>=3:return list(events)
    wave,rate=rt.detector.read_audio(raw);m=rt.candidate150
    f,t,z=m.w.spectrum(wave);ev=m.w.whiten(z);cache={};cs=[];X=[]
    for c in feature.gen.candidates(wave,rate):
        values=feature.chirplet_features(wave,rate,z,ev,c,cache)
        if len(feature.proto.recall_add(events,[(1.,c)],0.))>len(events):cs.append(c);X.append(values)
    if not cs:return list(events)
    scores=model.predict_proba(np.asarray(X,float))[:,1];i=int(np.argmax(scores))
    out=feature.proto.recall_add(events,[(float(scores[i]),cs[i])],cut)
    assert len(events)<=len(out)<=min(3,len(events)+1)
    return out

class EvidenceGate:
    """Reject candidate scores that lack the frozen physical evidence floors.

    The gate operates on the already computed features, and does not use a
    recording's name, synthetic target, or ground-truth labels at inference.
    """
    def __init__(self,model,flat_min=None,coherence_min=None):
        self.model=model
        self.flat_min=flat_min
        self.coherence_min=coherence_min

    def predict_proba(self,X):
        X=np.asarray(X,dtype=float)
        scores=np.asarray(self.model.predict_proba(X),dtype=float).copy()
        keep=np.ones(len(X),dtype=bool)
        if self.flat_min is not None: keep &= X[:,3]>=self.flat_min
        if self.coherence_min is not None: keep &= X[:,9]>=self.coherence_min
        scores[~keep,1]=0.0
        scores[~keep,0]=1.0
        return scores

class WideBinauralGate:
    """Keep movement, interaural contrast, or strong bilateral peaks.

    The 13-component wide-candidate vector has flat_margin at index 3 and
    log(selected-ear peak / opposite-ear peak) at index 7; indices 5 and 6
    are the two log1p spectral peak/floor ratios. This is not a complete
    fixed-tone detector, and real events can still be rejected.
    """
    def __init__(self,model,min_log_channel_ratio,min_log_bilateral_peak):
        self.model=model
        self.min_log_channel_ratio=float(min_log_channel_ratio)
        self.min_log_bilateral_peak=float(min_log_bilateral_peak)

    def predict_proba(self,X):
        X=np.asarray(X,dtype=float)
        scores=np.asarray(self.model.predict_proba(X),dtype=float).copy()
        unilateral=X[:,7]>=self.min_log_channel_ratio
        bilateral=(X[:,5]>=self.min_log_bilateral_peak) & (X[:,6]>=self.min_log_bilateral_peak)
        keep=(X[:,3]>=0.) | unilateral | bilateral
        scores[~keep,1]=0.0
        scores[~keep,0]=1.0
        return scores

def infer_experimental(raw,controls,wide_model,tree_model,tree_freeze,
                       chirp_model,chirp_cut,tree_floors,chirp_floors):
    """Run the experimental path without changing the production runtime."""
    tree=EvidenceGate(tree_model,tree_floors['flat_min'],tree_floors['coherence_min'])
    gated=controls.infer(raw,wide_model,tree,tree_freeze['old_cut'],tree_freeze['selected_cut'])
    chirp=EvidenceGate(chirp_model,chirp_floors['flat_min'],chirp_floors['coherence_min'])
    result=add(raw,gated['new'],chirp,chirp_cut)
    assert len(gated['new'])<=len(result)<=3
    return gated,result

def _trajectory_distance(a,b):
    """Average frequency separation over shared time for already valid tracks."""
    ta=np.asarray(a['times'],float); tb=np.asarray(b['times'],float)
    fa=np.asarray(a['frequencies'],float); fb=np.asarray(b['frequencies'],float)
    lo=max(float(ta[0]),float(tb[0])); hi=min(float(ta[-1]),float(tb[-1]))
    ts=ta[(ta>=lo)&(ta<=hi)]
    if len(ts)==0:return float('inf')
    return float(np.mean(np.abs(np.interp(ts,ta,fa)-np.interp(ts,tb,fb))))

def add_refined(raw,events,model,cut,refine_cut=.9):
    """Add as before, then refine non-Guard events without changing anchors.

    Only high-scoring, geometrically near-duplicate tracks can replace a
    representative. Truth, audio identity and SNR are never consulted.
    """
    wave,rate=rt.detector.read_audio(raw);m=rt.candidate150
    f,t,z=m.w.spectrum(wave);ev=m.w.whiten(z);cache={};cs=[];X=[]
    for candidate in feature.gen.candidates(wave,rate):
        cs.append(candidate);X.append(feature.chirplet_features(wave,rate,z,ev,candidate,cache))
    if not cs:return list(events)
    scores=model.predict_proba(np.asarray(X,float))[:,1]
    eligible=[i for i,c in enumerate(cs) if len(events)<3 and
              len(feature.proto.recall_add(events,[(1.,c)],0.))>len(events)]
    out=list(events)
    if eligible:
        i=max(eligible,key=lambda k:float(scores[k]))
        out=feature.proto.recall_add(events,[(float(scores[i]),cs[i])],cut)
    assert len(events)<=len(out)<=min(3,len(events)+1)
    original=list(out);refined=[dict(e) for e in out];used=set()
    for i in sorted(range(len(cs)),key=lambda k:float(scores[k]),reverse=True):
        if scores[i]<=refine_cut:break
        candidate=cs[i];options=[]
        for j,event in enumerate(original):
            if j in used or event['guard_kind'] is not None:continue
            ref=event['representative']
            # Preserve the earlier sub-grid two-peak solution: a coarse
            # chirplet-grid proposal can otherwise downgrade its accuracy.
            if ref.get('dechirp_pair',False):continue
            if not all(k in ref for k in ('start','end','times','frequencies')):continue
            if candidate['end']-candidate['start']<.95*(ref['end']-ref['start']):continue
            if rt.grouping.similar_trajectory(candidate,ref,max_distance=35.):
                options.append((_trajectory_distance(candidate,ref),j))
        if options:
            _,j=min(options);refined[j]['representative']=candidate
            refined[j]['representative_is_guard']=False
            refined[j]['members']=list(refined[j].get('members',[]))+[candidate]
            used.add(j)
    assert len(refined)==len(original) and all(a['anchor'] is b['anchor'] for a,b in zip(refined,original))
    assert all(a is b['representative'] for a,b in ((e['representative'],r) for e,r in zip(original,refined) if e['guard_kind'] is not None))
    return refined

def infer_refined(raw,controls,wide_model,tree_model,tree_freeze,
                  chirp_model,chirp_cut,tree_floors,chirp_floors,refine_cut=.9):
    tree=EvidenceGate(tree_model,tree_floors['flat_min'],tree_floors['coherence_min'])
    gated=controls.infer(raw,wide_model,tree,tree_freeze['old_cut'],tree_freeze['selected_cut'])
    chirp=EvidenceGate(chirp_model,chirp_floors['flat_min'],chirp_floors['coherence_min'])
    result=add_refined(raw,gated['new'],chirp,chirp_cut,refine_cut)
    assert len(gated['new'])<=len(result)<=3
    return gated,result

def infer_targeted(raw,controls,wide_model,tree_model,tree_freeze,
                   chirp_model,chirp_cut,tree_floors,chirp_floors,wide_floors,
                   refine_cut=.9):
    """Experimental combined path; caller supplies previously frozen models."""
    wide=WideBinauralGate(wide_model,wide_floors['min_log_channel_ratio'],
                         wide_floors['min_log1p_bilateral_peak'])
    return infer_refined(raw,controls,wide,tree_model,tree_freeze,chirp_model,
                         chirp_cut,tree_floors,chirp_floors,refine_cut)

def _tone_near_event(candidate,event,max_distance_hz=50.):
    """Conservatively suppress one near-simultaneous same-frequency duplicate.

    Because a tone can appear in both channels, either ear is compared. This
    geometric rule cannot resolve distinct simultaneous equal-frequency sources.
    """
    r=event['representative'];lo=max(float(candidate['start']),float(r['start']))
    hi=min(float(candidate['end']),float(r['end']))
    if hi-lo<.3 or hi-lo<.5*(candidate['end']-candidate['start']):return False
    if 'times' in r and 'frequencies' in r and len(r['times'])>=2:
        t=np.linspace(lo,hi,21);freq=np.interp(t,np.asarray(r['times'],float),np.asarray(r['frequencies'],float))
        distance=float(np.mean(np.abs(freq-candidate['frequency_hz'])))
    elif r.get('frequency_hz') is not None:
        distance=abs(float(r['frequency_hz'])-candidate['frequency_hz'])
    else:return False
    return bool(distance<=max_distance_hz)

def add_binaural_tone(raw,events,tone_cut):
    """Append at most one high-evidence tone; preserve all existing events."""
    if len(events)>=3:return list(events)
    wave,rate=rt.detector.read_audio(raw);candidates=tone_bank.candidates(wave,rate)
    ordered=sorted(candidates,key=lambda c:c['features'][0]+10.*c['features'][5],reverse=True)
    for candidate in ordered:
        score=float(candidate['features'][0]+10.*candidate['features'][5])
        if score<=tone_cut:break
        if any(_tone_near_event(candidate,e) for e in events):continue
        candidate=dict(candidate,score=score,tone_experimental=True)
        event=dict(anchor=candidate,representative=candidate,guard_kind=None,
                   representative_is_guard=False,members=[candidate],tone_experimental=True)
        out=list(events)+[event]
        assert len(out)<=3 and all(a is b for a,b in zip(events,out))
        return out
    return list(events)

def infer_with_tone(raw,controls,wide_model,tree_model,tree_freeze,chirp_model,
                    chirp_cut,tree_floors,chirp_floors,wide_floors,tone_cut,
                    refine_cut=.9):
    """Experimental pre-existing pipeline plus a frozen fixed-tone branch."""
    stages,events=infer_targeted(raw,controls,wide_model,tree_model,tree_freeze,
                                chirp_model,chirp_cut,tree_floors,chirp_floors,
                                wide_floors,refine_cut)
    result=add_binaural_tone(raw,events,tone_cut)
    assert len(events)<=len(result)<=min(3,len(events)+1)
    return stages,result

def extra_scale_candidates(raw):
    wave,rate=rt.detector.read_audio(raw)
    return {'short':scale_bank.candidates(wave,.30,rate),'long':scale_bank.candidates(wave,1.40,rate)}

def add_scaled_tone(events,banks,cuts,enabled):
    """Use a qualified scale only when the pre-existing path has a free slot."""
    if len(events)>=3:return list(events)
    items=[]
    for name in enabled:
        if name not in ('short','long') or name not in cuts:raise ValueError('unfrozen tone scale')
        for c in banks[name]:
            score=float(c['score']);margin=score-float(cuts[name])
            if margin>0:items.append((margin,name,c))
    items.sort(key=lambda x:x[0],reverse=True)
    for margin,name,candidate in items:
        if any(_tone_near_event(candidate,e) for e in events):continue
        candidate=dict(candidate,tone_experimental=True,tone_scale=name)
        event=dict(anchor=candidate,representative=candidate,guard_kind=None,representative_is_guard=False,
                   members=[candidate],tone_experimental=True,tone_scale=name)
        out=list(events)+[event]
        assert len(out)<=3 and all(a is b for a,b in zip(events,out))
        return out
    return list(events)

def tone_scale_variants(raw,events,base_cut,scale_cuts):
    """Keep the previous single-scale addition first, then try extra scales."""
    single=add_binaural_tone(raw,events,base_cut)
    if len(single)>len(events) or len(single)>=3:
        return {'single':single,'short':single,'long':single,'both':single}
    banks=extra_scale_candidates(raw)
    return {'single':single,
            'short':add_scaled_tone(single,banks,scale_cuts,('short',)),
            'long':add_scaled_tone(single,banks,scale_cuts,('long',)),
            'both':add_scaled_tone(single,banks,scale_cuts,('short','long'))}

def infer_frozen_long(raw,controls,wide_model,tree_model,tree_freeze,chirp_model,
                      chirp_cut,tree_floors,chirp_floors,wide_floors,
                      base_tone_cut,long_tone_cut,refine_cut=.9):
    """Selected experiment: prior path, conservative tone, then long window.

    The 0.3 s candidate is intentionally not selected because background
    reminders increased in its development replay. All thresholds are passed
    explicitly from the frozen experiment, not derived from an input recording.
    """
    stages,old=infer_targeted(raw,controls,wide_model,tree_model,tree_freeze,
                              chirp_model,chirp_cut,tree_floors,chirp_floors,
                              wide_floors,refine_cut)
    single=add_binaural_tone(raw,old,base_tone_cut)
    if len(single)>len(old) or len(single)>=3:return stages,single
    wave,rate=rt.detector.read_audio(raw)
    banks={'long':scale_bank.candidates(wave,1.40,rate)}
    result=add_scaled_tone(single,banks,{'long':long_tone_cut},('long',))
    assert len(old)<=len(result)<=min(3,len(old)+1)
    return stages,result

def _guard_track_distance(candidate, guard):
    """Frequency distance at the shared midpoint for an old point guard."""
    if candidate.get('channel') != guard.get('channel'):
        return float('inf')
    if guard.get('frequency_hz') is None:
        return float('inf')
    lo=max(float(candidate['start']),float(guard['start']))
    hi=min(float(candidate['end']),float(guard['end']))
    if hi-lo < .20 or hi-lo < .5*(guard['end']-guard['start']):
        return float('inf')
    hz=np.interp((lo+hi)/2.,np.asarray(candidate['times'],float),
                 np.asarray(candidate['frequencies'],float))
    return abs(float(hz)-float(guard['frequency_hz']))

def _refine_one_old_guard(events,candidates,scores,features,score_cut=.995):
    """Replace only a geometrically matching old-guard representative.

    This is a post-hoc experimental variant, not a protected-Guard guarantee:
    the original anchor and member survive but visible shape can change.
    """
    out=list(events)
    for i in sorted(range(len(candidates)),key=lambda k:float(scores[k]),reverse=True):
        if float(scores[i])<=score_cut:break
        if features[i][3]<0 or features[i][9]<.007003842035953266:continue
        c=candidates[i];matches=[]
        for j,e in enumerate(events):
            if e.get('guard_kind')!='old' or not e.get('representative_is_guard'):continue
            d=_guard_track_distance(c,e['representative'])
            if d<=60.:matches.append((d,j))
        if matches:
            _,j=min(matches);e=dict(events[j]);e['representative']=c
            e['representative_is_guard']=False
            e['members']=list(e.get('members',[]))+[c]
            e['guard_track_refined']=True;out[j]=e
            return out
    return out

def sweep_rescue_variants(raw,events,model,cut=.2294727490911606,guard_cut=.995):
    """A/B variants using existing 100-candidate chirplet search and model.

    Does not read target labels, file names, SNR, or dataset identifiers.
    The extra candidate fills an empty slot only; the guard variant is separate.
    """
    wave,rate=rt.detector.read_audio(raw);m=rt.candidate150
    f,t,z=m.w.spectrum(wave);ev=m.w.whiten(z);cache={};candidates=[];features=[]
    for c in feature.gen.candidates(wave,rate):
        candidates.append(c);features.append(feature.chirplet_features(wave,rate,z,ev,c,cache))
    if not candidates:
        return {'baseline':list(events),'rescue':list(events),'guard':list(events),'combined':list(events)}
    scores=model.predict_proba(np.asarray(features,float))[:,1]
    def append_one(evts):
        if len(evts)>=3:return list(evts)
        eligible=[i for i,c in enumerate(candidates)
                  if len(feature.proto.recall_add(evts,[(1.,c)],0.))>len(evts)]
        if not eligible:return list(evts)
        i=max(eligible,key=lambda j:float(scores[j]))
        return feature.proto.recall_add(evts,[(float(scores[i]),candidates[i])],cut)
    guard=_refine_one_old_guard(events,candidates,scores,features,guard_cut)
    rescue=append_one(events);combined=append_one(guard)
    assert len(events)<=len(rescue)<=min(3,len(events)+1)
    assert all(a is b for a,b in zip(events,rescue))
    assert len(guard)==len(events) and all(a['anchor'] is b['anchor'] for a,b in zip(events,guard))
    assert len(guard)<=len(combined)<=min(3,len(guard)+1)
    return {'baseline':list(events),'rescue':rescue,'guard':guard,'combined':combined}

def _balanced_prune_event(event):
    """Suppress a narrow slow/flat non-guard candidate; never erase a Guard.

    This rule is exploratory and can suppress real fixed or moving sounds.
    """
    c=event['representative'];v=c.get('evidence',{})
    if event.get('guard_kind') is not None:return False
    if event.get('tone_experimental') or c.get('tone_experimental') or c.get('dechirp_pair'):return False
    if float(v.get('energy',0.))<=0:return False
    slope=abs(float(c.get('slope_hz_s',0.)))
    return bool(0.<slope<=200. and float(v.get('flat_margin',0.))<1.)

def balanced_variants(raw,events,old_model,dev_model,posthoc_model,focus_model=None):
    """Compare dev-only and explicitly post-hoc policies on identical audio.

    Both candidate branches score only candidates eligible before pruning;
    Guard, tone and pre-existing pair-refined events are preserved. The current
    implementation never uses source identity, target labels or SNR at inference.
    """
    original=list(events);kept=[e for e in original if not _balanced_prune_event(e)]
    names=('baseline','prune_only','dev','posthoc')
    def out_without_candidate():
        result={'baseline':original,'prune_only':kept,'dev':list(kept),'posthoc':list(kept)}
        if focus_model is not None:result.update(conservative=list(kept),focus=list(kept))
        return result
    if len(original)>=3:return out_without_candidate()
    wave,rate=rt.detector.read_audio(raw);_,_,z=rt.candidate150.w.spectrum(wave);ev=rt.candidate150.w.whiten(z);cache={};cs=[];X=[];ranks=[];post=[]
    for rank,c in enumerate(balanced_gen.candidates(wave,rate,limit=1000),1):
        if len(feature.proto.recall_add(original,[(1.,c)],0.))==len(original):continue
        vals=feature.chirplet_features(wave,rate,z,ev,c,cache)
        cs.append(c);X.append(vals);ranks.append(rank)
        post.append(len(feature.proto.recall_add(original,[(1.,c)],0.))>len(original))
    if not cs:return out_without_candidate()
    X=np.asarray(X,float);F=balanced_features.encode(X,old_model);ranks=np.asarray(ranks);post=np.asarray(post,bool)
    def append(model,gate,limit,cut,name):
        scores=model.predict_proba(F)[:,1]
        mask=(ranks<=limit)&(X[:,9]>=.007003842035953266)
        if gate=='flat_coh':mask &= X[:,3]>=0.
        elif gate!='coh':raise ValueError('unsupported balanced gate')
        ix=np.flatnonzero(mask)
        if not len(ix):return list(kept)
        i=int(ix[np.argmax(scores[ix])]);score=float(scores[i])
        if score<=cut or not post[i]:return list(kept)
        c=dict(cs[i],balanced_rank_score=score,balanced_policy=name)
        result=feature.proto.recall_add(kept,[(score,c)],cut)
        assert len(result)<=3 and all(any(e is x for x in result) for e in kept)
        return result
    dev=append(dev_model,'flat_coh',1000,.9947186864880887,'dev')
    posthoc=append(posthoc_model,'coh',100,.19954088003220183,'posthoc')
    result={'baseline':original,'prune_only':kept,'dev':dev,'posthoc':posthoc}
    if focus_model is not None:
        # This threshold was chosen using the same 78 background windows; it is
        # an exploratory comparison, not a sealed calibration or probability.
        conservative=append(posthoc_model,'coh',100,.36,'focus_primary')
        focus=list(conservative)
        if len(conservative)==len(kept):
            # Low-energy, temporally continuous candidates need separate ranking;
            # eligibility was checked after physical evidence was calculated.
            mask=(ranks<=100)&post&(X[:,0]<=2.5)&(X[:,4]>=.35)&(X[:,9]>=.015)
            ix=np.flatnonzero(mask)
            if len(ix):
                scores=focus_model.predict_proba(F)[:,1]
                i=int(ix[np.argmax(scores[ix])]);score=float(scores[i])
                if score>.000831 and X[i,7]>=4. and X[i,1]>=0.:
                    c=dict(cs[i],balanced_rank_score=score,balanced_policy='focus_weak')
                    focus=feature.proto.recall_add(kept,[(score,c)],.000831)
        assert len(focus)<=3 and all(any(e is x for x in focus) for e in kept)
        result.update(conservative=conservative,focus=focus)
    return result

def binaural_protected_variants(raw,events,old_model,dev_model,posthoc_model,focus_model=None):
    """Protect prior strong unilateral or bilateral tone-like events before prune.

    Protection uses the frozen physical peak thresholds from the earlier
    wide-binaural gate. On malformed event features, conservatively protect.
    Thresholds were reused after seeing regression; this is development only.
    """
    targets=[e for e in events if _balanced_prune_event(e)]
    if not targets:return balanced_variants(raw,events,old_model,dev_model,posthoc_model,focus_model)
    wave,rate=rt.detector.read_audio(raw);protected=set()
    for e in targets:
        try:
            x=feature.proto.recall_features(wave,rate,e['representative'])
            unilateral=x[7]>=2.3604600314000463
            bilateral=x[5]>=3.0559889570459218 and x[6]>=3.0559889570459218
            if unilateral or bilateral:protected.add(id(e))
        except (ValueError,KeyError,IndexError,TypeError):
            protected.add(id(e))
    shadow=[];restore={}
    for e in events:
        if id(e) in protected:
            clone=dict(e,tone_experimental=True);shadow.append(clone);restore[id(clone)]=e
        else:shadow.append(e)
    result=balanced_variants(raw,shadow,old_model,dev_model,posthoc_model,focus_model)
    return {name:[restore.get(id(e),e) for e in entries] for name,entries in result.items()}

def empty_scene_residual_rescue(raw,events,model_a,model_b,cut_a,cut_b):
    """Append at most one candidate, exclusively when the prior scene is empty.

    Uses a 0.9-second local, frequency-dependent two-channel residual and two
    frozen physical-feature rankers. It never reads a filename, target label,
    data-set identity or known SNR. This is a post-hoc development branch.
    """
    original=list(events)
    if original:return original
    wave,rate=rt.detector.read_audio(raw)
    candidates=weak90_bank.candidates(wave,rate,limit=100)
    if not candidates:return original
    X=np.asarray([weak90_features.extract(wave,rate,c) for c in candidates],float)
    F=weak90_features.encode(X)
    for model,cut,gate,name in (
        (model_a,float(cut_a),(X[:,2]>=0.)&(X[:,10]<=.8)&(X[:,5]>=.018),'rawtrain_hist'),
        (model_b,float(cut_b),(X[:,2]>=0.)&(X[:,5]>=.018),'residualtrain_extra'),
    ):
        ix=np.flatnonzero(gate)
        if not len(ix):continue
        scores=model.predict_proba(F)[:,1];i=int(ix[np.argmax(scores[ix])]);score=float(scores[i])
        if score<=cut:continue
        c=dict(candidates[i],empty_scene_residual=True,empty_scene_rank_score=score,empty_scene_ranker=name)
        result=feature.proto.recall_add(original,[(score,c)],cut)
        assert len(result)<=1
        return result
    return original

def empty_scene_fine_rescue(raw,events,model,cut,max_contrast=3.):
    """Try a finer slope grid only if the previous experimental stage is empty.

    This is post-hoc research code; candidate generation and ranking do not use
    filenames, data set identifiers, target truth or supplied SNR.
    """
    original=list(events)
    if original:return original
    wave,rate=rt.detector.read_audio(raw)
    candidates=weak90_fine_bank.candidates(wave,rate,limit=100)
    if not candidates:return original
    X=np.asarray([weak90_features.extract(wave,rate,c) for c in candidates],float)
    gate=(X[:,2]>=0.)&(X[:,2]<=float(max_contrast))&(X[:,5]>=.018)&(X[:,10]<=.8)&(X[:,13]>=.6)&(X[:,3]<=1000./1200.)
    ix=np.flatnonzero(gate)
    if not len(ix):return original
    scores=model.predict_proba(weak90_features.encode(X))[:,1];i=int(ix[np.argmax(scores[ix])]);score=float(scores[i])
    if score<=float(cut):return original
    c=dict(candidates[i],empty_scene_residual=True,empty_scene_rank_score=score,empty_scene_ranker='fine_residual_extra')
    result=feature.proto.recall_add(original,[(score,c)],float(cut))
    assert len(result)<=1
    return result
