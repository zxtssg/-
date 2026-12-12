"""Uniform matching regression tests."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
from evaluate_track_unified import unified_match

def test_same_constant_trajectory_and_candidate():
 truth={'channel':'left','start':2.,'end':3.,'frequency_hz':1000.,'frequency_min_hz':400.,'frequency_max_hz':1600.}
 t=np.linspace(2,3,101);old={'channel':'left','start':2.,'end':3.,'frequency_hz':1000.};track={'channel':'left','start':2.,'end':3.,'times':t.tolist(),'frequencies':np.full(len(t),1000.).tolist()}
 for shape in ('tone','pulse_train','chirp'):
  assert unified_match(old,truth,shape,False) and unified_match(track,truth,shape,True)
 old['channel']='right';track['channel']='right'
 assert not unified_match(old,truth,'tone',False) and not unified_match(track,truth,'tone',True)

def test_short_wrong_frequency_or_disjoint_rejected():
 truth={'channel':'left','start':2.,'end':3.,'frequency_hz':1000.,'frequency_min_hz':400.,'frequency_max_hz':1600.}
 for cand in [{'channel':'left','start':2.,'end':2.005,'frequency_hz':1000.},{'channel':'left','start':2.,'end':3.,'frequency_hz':1100.},{'channel':'left','start':4.,'end':5.,'frequency_hz':1000.}]:
  assert not unified_match(cand,truth,'tone',False)
