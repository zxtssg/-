"""Experimental sweep gate; excludes slow sweeps. Not production calibrated."""
import numpy as np
from evaluate_sweep_channel import sweep_score

def sweep_gate_score(track, min_slope=500.):
 t=np.asarray(track['times'], dtype=float); f=np.asarray(track['frequencies'],dtype=float)
 if len(t)<5 or t[-1]<=t[0]: return 0.
 slope=float(np.polyfit(t-t[0],f,1)[0])
 return sweep_score(track) if abs(slope)>=min_slope else 0.
