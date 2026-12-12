import numpy as np
from sweep_fast_gate import sweep_gate_score

def track(slope):
 t=np.arange(25)*.012
 return {'times':t.tolist(),'frequencies':(1000+slope*t).tolist(),'score':10.}

def test_gate_accepts_both_fast_directions():
 assert sweep_gate_score(track(1000))>0
 assert sweep_gate_score(track(-1000))>0

def test_gate_excludes_slow_and_short():
 assert sweep_gate_score(track(300))==0
 assert sweep_gate_score({'times':[0,.01], 'frequencies':[1,2], 'score':10})==0
