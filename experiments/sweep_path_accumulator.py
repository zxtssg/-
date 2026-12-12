"""Experimental path energy accumulation; no per-frame peak eligibility required."""
import numpy as np
from scipy import signal,ndimage
RATE=22050;FFT=1024;HOP=256
SLOPES=(-1500.,-1000.,-600.,-300.,-150.,150.,300.,600.,1000.,1500.)

def tracks(audio):
 f,t,z=signal.stft(np.asarray(audio).T,RATE,nperseg=FFT,noverlap=FFT-HOP,boundary=None,padded=False,axis=-1);m=np.abs(z);bins=np.flatnonzero((f>=150)&(f<=5000));f=f[bins];m=m[:,bins,:];n=m.shape[-1];half=27;df=RATE/FFT;dt=HOP/RATE;found=[]
 for channel in (0,1):
  db=20*np.log10(m[channel]+1e-8);floor=np.median(db,axis=1,keepdims=True);temporal=db-floor
  # Contrast against neighbouring frequencies (exclude central three bins).
  near=np.maximum(ndimage.shift(db,(4,0),order=0,mode='nearest'),ndimage.shift(db,(-4,0),order=0,mode='nearest'))
  evidence=np.clip(.5*temporal+.5*(db-near),-8,12).astype(np.float32)
  for slope in SLOPES:
   accum=np.zeros_like(evidence);valid=np.ones_like(evidence,dtype=bool)
   for k in range(-half,half+1):
    shift=int(round(slope*k*dt/df));view=ndimage.shift(evidence,(-shift,-k),order=0,mode='constant',cval=-8,prefilter=False);accum+=view
    if shift>0:valid[-shift:,:]=False
    elif shift<0:valid[:-shift,:]=False
   accum/=np.sqrt(2*half+1);valid[:,:half]=False;valid[:,n-half:]=False;accum[~valid]=-1e6
   peak=(accum==ndimage.maximum_filter(accum,size=(7,15),mode='nearest'));idx=np.flatnonzero(peak & (accum>0))
   if not len(idx):continue
   idx=idx[np.argsort(accum.ravel()[idx])[-3:]]
   for ix in idx:
    fi,ti=np.unravel_index(ix,accum.shape);tt=t[ti-half:ti+half+1];ff=f[fi]+slope*(tt-t[ti]);found.append({'start':float(tt[0]),'end':float(tt[-1]),'times':tt.tolist(),'frequencies':ff.tolist(),'channel':('left','right')[channel],'score':float(accum[fi,ti]),'support_frames':len(tt),'slope_hz_s':slope})
 found.sort(key=lambda c:c['score'],reverse=True);chosen=[]
 for c in found:
  if any(c['channel']==x['channel'] and abs((c['start']+c['end'])/2-(x['start']+x['end'])/2)<.25 and abs(np.median(c['frequencies'])-np.median(x['frequencies']))<150 for x in chosen):continue
  chosen.append(c)
  if len(chosen)==3:break
 return chosen
