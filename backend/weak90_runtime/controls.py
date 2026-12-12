import numpy as np
import stereo_track_runtime as rt
import stereo_track_pair as pair, stereo_track_flat as flat
from . import proto

def infer(raw,old,model,old_cut,new_cut):
    models=rt._models();mod=rt.candidate150;wave,rate=rt.detector.read_audio(raw);base=rt.guard(raw,models)
    f,t,z=mod.w.spectrum(wave);ev=mod.w.whiten(z);a=mod.fine_candidates(f,t,ev);b=mod.expanded_candidates(f,t,ev)
    for c in a+b:c['evidence']=mod.evidence(c,ev,z)
    pool=rt.grouping.merge_candidates(a,b,rt.Ranker(models['ranker']))
    page=pair.refine_events(wave,rate,flat.suppress(rt.grouping.group_events(base,pool,models['ranker']['threshold'])))
    cs=[c for c in sorted(pool,key=lambda c:c['unified_score'],reverse=True)[:30]
        if len(page)<3 and len(proto.recall_add(page,[(1.,c)],0.))>len(page)]
    X=np.asarray([proto.recall_features(wave,rate,c) for c in cs]) if cs else None
    prior=proto.recall_add(page,list(zip(old.predict_proba(X)[:,1],cs)) if cs else [],old_cut)
    new=proto.recall_add(prior,list(zip(model.predict_proba(X)[:,1],cs)) if cs else [],new_cut)
    assert len(page)<=len(prior)<=len(new)<=3
    return {'page':page,'prior':prior,'new':new}
