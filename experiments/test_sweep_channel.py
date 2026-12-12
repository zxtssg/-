import numpy as np
from evaluate_sweep_channel import sweep_score

def make(f):
 return {'times':(np.arange(len(f))*.01).tolist(),'frequencies':list(f),'score':10.}

def test_sweep_beats_flat_or_backtracking():
 assert sweep_score(make(np.arange(10)*10+500))>0
 assert sweep_score(make([500]*10))==0
 assert sweep_score(make([500,510]*5)) < sweep_score(make(np.arange(10)*10+500))

def test_direction_symmetric_and_short():
 assert abs(sweep_score(make(np.arange(10)*10+500))-sweep_score(make(600-np.arange(10)*10)))<1e-8
 assert sweep_score(make([1,2,3]))==0
