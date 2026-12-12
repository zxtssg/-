import numpy as np
import pytest
import stereo_background_contrast as d
import weak_path_oracle as w

def fixture(slope=710.):
    t=np.arange(100)*w.DT; f=(np.arange(120)+7)*w.DF
    c=w.candidate(f,t,0,slope,50,50,12.)
    z=np.full((2,len(f),len(t)),.01,complex)
    bins=c['fi']+np.asarray(w.shifts(slope));times=c['ti']+w.K
    z[0,bins,times]=.1
    return c,z,bins,times

def parts(c,z):
    return d.evidence(c,w.whiten(z),z)

def test_between_ear_double_difference_and_gain_invariance():
    c,z,_,_=fixture(); v=parts(c,z)
    assert v['stereo']>0 and v['flat_margin']>0
    gain=z*np.array([.45,1.9])[:,None,None]
    np.testing.assert_allclose(parts(c,gain)['stereo'],v['stereo'],atol=1e-7)
    z[1]=z[0]*.5
    assert abs(parts(c,z)['stereo'])<1e-7

def test_swap_ears_preserves_evidence_and_scores():
    c,z,_,_=fixture()
    s=d.scores(parts(c,z))
    v=d.scores(parts(dict(c,channel='right'),z[::-1]))
    assert all(np.isclose(s[k],v[k]) for k in d.VARIANTS)

def test_stationary_and_short_impulse_do_not_get_sweep_evidence():
    c,z,b,t=fixture()
    true=parts(c,z)
    z[:]=.01;z[0,c['fi'],:]=.1
    assert parts(c,z)['flat_margin']<0
    z[:]=.01;z[0,b[:4],t[:4]]=.1
    assert parts(c,z)['stereo']<true['stereo']
    assert parts(c,z)['continuity']<true['continuity']

def test_spatial_deduplication_and_strict_cut():
    c,_,_,_=fixture();c.update(duplicate=False,scores={'full':3.})
    b=dict(c,scores={'full':2.})
    assert len(d.select([c,b],3,1.))==1
    assert not d.select([c],3,3.) and not d.select([c],0,1.)
    assert not d.select([dict(c,duplicate=True)],3,1.)

def test_fine_bank_agrees_with_frozen_bank(monkeypatch):
    x=np.random.default_rng(5321).normal(0,.01,(3*w.RATE,2))
    f,t,z=w.spectrum(x);ev=w.whiten(z)
    monkeypatch.setattr(w,'SLOPES',d.GRID)
    ref=w.bank(ev,f,t)[0];got=d.fine_candidates(f,t,ev)
    assert [w.brief(c) for c in got]==[w.brief(c) for c in ref]
