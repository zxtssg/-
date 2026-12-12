import numpy as np
import pytest
import top10_stereo_contrast as t
import stereo_background_contrast as v1
import weak_path_oracle as w


def test_wider_pool_has_identical_reference_prefix():
    wave=np.random.default_rng(23).normal(0,.008,(3*w.RATE,2))
    f,tt,z=w.spectrum(wave); ev=w.whiten(z)
    old=v1.fine_candidates(f,tt,ev); wide=t.candidates(f,tt,ev)
    assert len(wide)==10
    assert list(map(w.brief,old))==list(map(w.brief,wide[:3]))


def test_candidate_ten_can_win_but_display_never_exceeds_three():
    f=(7+np.arange(210))*w.DF; times=np.arange(95)*w.DT
    pool=[]
    for i in range(10):
        c=w.candidate(f,times,0,270.,10+16*i,46,60.-i)
        c.update(scores={'full':float(i)},duplicate=False);pool.append(c)
    assert len(t.render([],pool,10,-1.))==3
    old=[('old',{})]*2
    assert t.render(old,pool,10,5.)[0] is pool[9] and len(t.render(old,pool,10,5.))==1
    assert not t.render(old,pool,3,5.) and not t.render(old+[('old',{})],pool,10,-1.)
    pool[9]['duplicate']=True
    assert t.render(old,pool,10,5.)[0] is pool[8]
    assert not t.render(old,pool,10,8.)


def test_rejects_widened_output_or_nonfinite_cut():
    with pytest.raises(ValueError): t.render([('old',{})]*4,[],10,0.)
    with pytest.raises(ValueError): t.render([],[],10,np.nan)
