"""Diagnostic copy must retain the exact production top-3 result."""
import sys
from pathlib import Path
import numpy as np
from scipy import signal
sys.path.insert(0,str(Path(__file__).resolve().parent))
import stereo_spectral_track_baseline as old
import stereo_spectral_track_all_candidates as full

def test_full_list_keeps_original_top3():
 t=np.arange(old.RATE*4)/old.RATE;rng=np.random.default_rng(48);x=rng.normal(0,.003,(len(t),2));mask=(t>=1)&(t<2);x[mask,0]+=.1*signal.chirp(t[mask]-1,500,1,1700)
 extended=full.tracks(x);assert old.tracks(x)==extended[:3];assert len(extended)>=len(old.tracks(x))

def test_full_list_silence_empty():
 x=np.zeros((old.RATE,2));assert old.tracks(x)==full.tracks(x)==[]
