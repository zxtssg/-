import numpy as np
import weak_path_oracle as w
import check_constant_competition as c

def test_zero_slope_strict_competition_and_same_channel():
    ev=np.zeros((2,100,100),dtype=np.float32)
    candidate=dict(channel='left',fi=50,ti=50,score=10.)
    ev[0,50,50+w.K]=10*w.DEN/len(w.K)
    score=float(np.sum(ev[0,50,50+w.K])/w.DEN)
    candidate['score']=score
    assert not c.passes(candidate,ev)
    candidate['score']=score+0.01
    assert c.passes(candidate,ev)
    candidate['channel']='right'
    assert c.passes(candidate,ev)

def test_preserves_existing_and_never_refills(monkeypatch):
    monkeypatch.setattr(c,'original_choose',lambda *args:[{'score':1},{'score':2}])
    monkeypatch.setattr(c,'passes',lambda v,ev:v['score']==2)
    assert c.filtered_choose(None,None,None,[('old',{})])==[{'score':2}]
