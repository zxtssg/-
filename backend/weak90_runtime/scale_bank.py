"""Additional fixed-frequency short/long window proposals, no truth inputs."""
import numpy as np
from scipy import ndimage,signal
RATE=22050;FFT=2048;HOP=256;LIMIT=100
def candidates(wave,seconds,rate=RATE):
 if seconds not in (.30,1.40):raise ValueError('supported windows are 0.30 and 1.40 seconds')
 wave=np.asarray(wave,float)
 if rate!=RATE or wave.ndim!=2 or wave.shape[1]!=2 or len(wave)<8*rate:raise ValueError('expected eight-second stereo')
 f,t,z=signal.stft(wave.T,rate,nperseg=FFT,noverlap=FFT-HOP,boundary=None,padded=False,axis=-1);band=(f>=300)&(f<=4500);f=f[band];z=z[:,band,:]
 power=np.abs(z)**2;db=10*np.log10(power+1e-14);n=max(5,int(round(seconds*rate/HOP)));n+=1-n%2
 core=ndimage.uniform_filter1d(db,size=n,axis=-1,mode='nearest');shift=int(round((seconds+.20)*rate/HOP))
 before=np.roll(core,shift,axis=-1);after=np.roll(core,-shift,axis=-1)
 has_before=np.arange(len(t))>=shift+n//2;has_after=np.arange(len(t))<len(t)-shift-n//2
 cnt=has_before.astype(float)+has_after.astype(float);valid=(cnt>0)&(np.arange(len(t))>=n//2)&(np.arange(len(t))<len(t)-n//2)
 ref=(before*has_before[None,None,:]+after*has_after[None,None,:])/np.maximum(cnt[None,None,:],1)
 excess=core-ref;local=ndimage.uniform_filter1d(db,size=31,axis=1,mode='nearest')
 prominence=ndimage.uniform_filter1d(db-local,size=n,axis=-1,mode='nearest')
 minexc=np.minimum(excess[0],excess[1]);minprom=np.minimum(prominence[0],prominence[1]);proposal=minexc+.3*np.clip(minprom,-10,25);proposal[:,~valid]=-1e6
 peaks=(proposal==ndimage.maximum_filter(proposal,size=(7,max(9,int(round(seconds*rate/HOP/2))|1)),mode='nearest'))&(proposal>0)
 ids=np.flatnonzero(peaks);order=ids[np.argsort(proposal.ravel()[ids])[::-1]]
 cross=z[0]*np.conj(z[1]);crossm=ndimage.uniform_filter1d(cross.real,size=n,axis=-1,mode='nearest')+1j*ndimage.uniform_filter1d(cross.imag,size=n,axis=-1,mode='nearest')
 smooth=ndimage.uniform_filter1d(power,size=n,axis=-1,mode='nearest');coh=np.clip(abs(crossm)/(np.sqrt(smooth[0]*smooth[1])+1e-14),0,1)
 out=[]
 for ix in order:
  fi,ti=np.unravel_index(int(ix),proposal.shape);freq=float(f[fi]);mid=float(t[ti]);sep=max(.15,seconds/2)
  if any(abs(freq-r['frequency_hz'])<35 and abs(mid-r['mid'])<sep for r in out):continue
  start=max(0.,mid-seconds/2);end=min(len(wave)/rate,mid+seconds/2);ts=np.linspace(start,end,61);ch=int(np.argmax(smooth[:,fi,ti]))
  out.append(dict(channel=('left','right')[ch],start=start,end=end,mid=mid,frequency_hz=freq,slope_hz_s=0.,score=float(proposal[fi,ti]+10*coh[fi,ti]),
                  times=ts,frequencies=np.full(len(ts),freq),support_frames=len(ts),scale=seconds))
  if len(out)==LIMIT:break
 return out
def matches(c,q):
 overlap=min(c['end'],q['end'])-max(c['start'],q['start'])
 return bool(abs(c['frequency_hz']-q['frequency_hz'])<=30 and overlap>=min(.15,.5*(c['end']-c['start'])))
