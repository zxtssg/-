"""Two-branch experimental sweep score, no truth-dependent inputs."""
import numpy as np
from evaluate_sweep_channel import sweep_score

def branch_score(c):
 t=np.asarray(c['times'],float);f=np.asarray(c['frequencies'],float)
 if len(t)<5 or t[-1]<=t[0]:return None,0.
 slope,intercept=np.polyfit(t-t[0],f,1); a=abs(slope)
 if a<100:return None,0.
 if a>=500:return 'fast',sweep_score(c)
 movement=float(np.abs(np.diff(f)).sum());direction=abs(float(f[-1]-f[0]))/movement if movement else 0.
 residual=float(np.median(np.abs(f-(slope*(t-t[0])+intercept))))
 return 'slow',float(c['score']*direction/(1+residual/50.))
