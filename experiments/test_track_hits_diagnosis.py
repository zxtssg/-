"""Verify temporal-coverage measurement for reproduced ridge tracks."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
import diagnose_track_hits_and_background as d

def test_perfect_and_off_frequency_coverage():
 r=d.ridge;hop=r.HOP/r.RATE;t0=r.NFFT/(2*r.RATE); t=t0+np.arange(200)*hop;t=t[(t>=1)&(t<=1.9)]
 truth={'start':1.,'end':1.9,'frequency_min_hz':500.,'frequency_max_hz':1400.}
 freq=500+1000*(t-1);base={'start':float(t[0]),'end':float(t[-1]),'channel':'left','times':t.tolist(),'frequencies':freq.tolist(),'score':20.,'support_frames':len(t)}
 good=d.score_track(base,truth);assert good['coverage']>0.98 and good['longest_matched_s']>0.85
 bad=dict(base,frequencies=(freq+300).tolist());s=d.score_track(bad,truth);assert s['coverage']==0 and s['longest_matched_s']==0

def test_partial_track_coverage_is_not_full():
 r=d.ridge;hop=r.HOP/r.RATE;t0=r.NFFT/(2*r.RATE);t=t0+np.arange(200)*hop;t=t[(t>=1.2)&(t<=1.4)];f=500+1000*(t-1)
 truth={'start':1.,'end':1.9,'frequency_min_hz':500.,'frequency_max_hz':1400.}
 c={'start':float(t[0]),'end':float(t[-1]),'channel':'left','times':t.tolist(),'frequencies':f.tolist(),'score':20.,'support_frames':len(t)}
 assert .15<d.score_track(c,truth)['coverage']<.3
