import numpy as np
from sweep_path_accumulator import tracks,RATE

def test_path_accumulation_on_clean_up_chirp_and_noise_is_finite():
 t=np.arange(RATE*3)/RATE;dt=np.clip(t-1,0,.9);env=((t>=1)&(t<=1.9)).astype(float);x=np.random.default_rng(3).normal(0,.0001,(len(t),2));x[:,0]+=.05*env*np.sin(2*np.pi*(1000*dt+150*dt**2));result=tracks(x)
 assert 0<len(result)<=3
 assert all(np.isfinite(c['score']) and len(c['times'])==55 for c in result)
 assert any(c['channel']=='left' and c['slope_hz_s']>0 for c in result)
