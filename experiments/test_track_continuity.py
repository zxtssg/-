import numpy as np
from evaluate_track_continuity import continuity

def test_linearity_reward_without_changing_original():
 t=np.arange(10)*.01; base={'times':t.tolist(),'frequencies':(500+300*t).tolist(),'score':10.}
 rough=dict(base,frequencies=(500+300*t+np.array([0,100,-100,100,-100,100,-100,100,-100,0])).tolist())
 assert abs(continuity(base)-10)<1e-9
 assert 0<continuity(rough)<continuity(base)
 assert base['score']==10.

def test_short_track_has_zero_score():
 assert continuity({'times':[0,.01], 'frequencies':[1,2], 'score':9})==0
