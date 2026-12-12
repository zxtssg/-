"""Truth-free, locally regularized cross-channel residual long-chirp bank."""
import numpy as np
from scipy import fft,ndimage,signal
import stereo_track_runtime as rt
SLOPES=tuple(sign*s for s in range(155,1201,20) for sign in (-1,1));HALF=39

def _local(v):
 return (ndimage.uniform_filter1d(v,257,axis=0,mode='nearest')*257-ndimage.uniform_filter1d(v,11,axis=0,mode='nearest')*11)/(257-11)
def _limit(h):
 a=abs(h);return h*np.minimum(1.,2./np.maximum(a,1e-12))
def candidates(wave,rate=22050,limit=1000):
 if rate!=22050 or not 1<=limit<=5000:raise ValueError('unsupported rate or budget')
 f,t,_=rt.candidate150.w.spectrum(wave);pooled=[]
 for ti in range(HALF,len(t)-HALF,22):
  start=max(0,int(round(t[ti-HALF]*rate)));end=min(len(wave),int(round(t[ti+HALF]*rate)))
  if end-start<int(.7*rate):continue
  x=np.asarray(wave[start:end],float);n=fft.next_fast_len(2*len(x));rel=np.arange(len(x))/rate-(len(x)-1)/(2*rate);win=np.hanning(len(x));hz=fft.fftfreq(n,1/rate);band=(hz>=150)&(hz<=5000);bf=hz[band];distance=max(1,int(round(10/(rate/n))))
  for slope in SLOPES:
   rot=np.exp(-1j*np.pi*slope*rel*rel)*win;z=fft.fft(x*rot[:,None],n=n,axis=0,workers=1)[band];power=np.abs(z)**2;local=np.maximum(_local(power),1e-20);cross=z[:,0]*np.conj(z[:,1]);cross_local=_local(cross.real)+1j*_local(cross.imag);ridge=.03*max(float(np.median(local)),1e-20);h0=_limit(cross_local/(local[:,1]+ridge));h1=_limit(np.conj(cross_local)/(local[:,0]+ridge));res=np.column_stack((z[:,0]-h0*z[:,1],z[:,1]-h1*z[:,0]));p=np.abs(res)**2;floor=np.maximum(_local(p),1e-20);ratio=p/floor
   for ch in (0,1):
    ix=signal.find_peaks(ratio[:,ch],distance=distance)[0]
    if not len(ix):continue
    ix=ix[np.argsort(ratio[ix,ch])[-3:]]
    for i in ix:
     fc=float(bf[i]);lo=fc+slope*(t[ti-HALF]-t[ti]);hi=fc+slope*(t[ti+HALF]-t[ti])
     if min(lo,hi)<f[0] or max(lo,hi)>f[-1]:continue
     pooled.append((float(ratio[i,ch]),ch,float(slope),int(ti),fc,float(ratio[i,1-ch])))
 pooled.sort(key=lambda x:x[0],reverse=True);chosen=[]
 for score,ch,slope,ti,fc,opp in pooled:
  if any(ch==v[1] and abs(t[ti]-t[v[3]])<.20 and abs(fc-v[4])<35. and abs(slope-v[2])<60. for v in chosen):continue
  chosen.append((score,ch,slope,ti,fc,opp))
  if len(chosen)>=limit:break
 result=[]
 for score,ch,slope,ti,fc,opp in chosen:
  tt=t[ti-HALF:ti+HALF+1];ff=fc+slope*(tt-t[ti]);fi=int(np.argmin(abs(f-fc)))
  result.append({'channel':('left','right')[ch],'slope_hz_s':slope,'score':score,'start':float(tt[0]),'end':float(tt[-1]),'times':tt,'frequencies':ff,'support_frames':len(tt),'fi':fi,'ti':ti,'coherent_peak_ratio':score,'opposite_peak_ratio':opp,'coherent_peak_hz':fc,'stereo_residual_experimental':True})
 return result

