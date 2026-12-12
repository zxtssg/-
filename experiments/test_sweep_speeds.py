import numpy as np
from evaluate_sweep_speeds import make_chirp,coverage

def test_up_down_truth_and_weak_snr():
 x=np.random.default_rng(1).normal(0,.02,(22050*3,2))
 for d in (-1,1):
  _,truth=make_chirp(x,'none',1500,1.,0,400,d)
  assert abs(truth['snr_db']+25)<.2
  assert (truth['frequency_end_hz']-truth['frequency_start_hz'])*d>0
  candidate={'channel':'left','start':1.,'end':1.9,'times':[1.,1.9],'frequencies':[truth['frequency_start_hz'],truth['frequency_end_hz']]}
  n,cov=coverage(candidate,truth,True);assert n>70 and cov>.99
