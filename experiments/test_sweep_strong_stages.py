import numpy as np
from evaluate_sweep_snr import generate
from evaluate_sweep_strong_stages import categorize

def test_stage_categories():
 assert categorize(False,False,False,False)=='no_strict_track'
 assert categorize(True,False,False,False)=='not_eligible'
 assert categorize(True,True,False,False)=='model_rejected'
 assert categorize(True,True,True,False)=='rank_or_no_slot'
 assert categorize(True,True,True,True)=='hit'

def test_strong_snr_pcm_and_direction():
 x=np.random.default_rng(2).normal(0,.02,(22050*3,2))
 for snr in (-10.,-5.,0.):
  _,v=generate(x,'none',1500,1.,0,400,-1,snr)
  assert abs(v['snr_db']-snr)<.2
  assert v['frequency_start_hz']>v['frequency_end_hz']
