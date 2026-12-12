import numpy as np
from sweep_two_branch import branch_score
from evaluate_sweep_two_branch import strict

def track(slope):
 t=np.arange(78)*256/22050+1024/(2*22050)
 return {'times':t.tolist(),'frequencies':(1000+slope*t).tolist(),'score':10.,'channel':'left','start':t[0],'end':t[-1]}

def test_separate_speeds_and_direction():
 assert branch_score(track(200))[0]=='slow'
 assert branch_score(track(-800))[0]=='fast'
 assert branch_score(track(0))[0] is None

def test_strict_rejects_flat_and_wrong_slope():
 c=track(200);a,b=c['times'][0],c['times'][-1];truth={'start':a,'end':b,'frequency_start_hz':1000+200*a,'frequency_end_hz':1000+200*b,'channel':'left'}
 assert strict(c,truth)
 assert not strict(track(0),truth)
 assert not strict(track(-200),truth)
