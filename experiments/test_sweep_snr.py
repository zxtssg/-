import numpy as np
from evaluate_sweep_snr import generate
from evaluate_sweep_speeds import make_chirp

def test_original_injection_is_reproduced_and_snr():
 x=np.random.default_rng(1).normal(0,.02,(22050*3,2))
 old,truth=make_chirp(x,'right_055',1500,1.,1,400,-1)
 new,truth2=generate(x,'right_055',1500,1.,1,400,-1,-25.)
 assert new==old and truth2==truth
 for snr in (-20.,-15.):
  _,v=generate(x,'none',1500,1.,0,400,1,snr);assert abs(v['snr_db']-snr)<.2
