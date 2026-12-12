import numpy as np
from scipy import fft,ndimage,signal
import stereo_track_runtime as rt
from types import SimpleNamespace
weak=SimpleNamespace(RATE=22050,HALF=27)
SLOPES=tuple(sign*s for s in range(150,1201,75) for sign in (-1,1))

def candidates(wave,rate=22050,limit=1000):
    if rate!=weak.RATE or not 100<=limit<=2000:raise ValueError('unsupported sampling rate or search budget')
    f,t,_=rt.candidate150.w.spectrum(wave);half=weak.HALF;pooled=[]
    for ti in range(half,len(t)-half,22):
        start=max(0,int(round(t[ti-half]*rate)));end=min(len(wave),int(round(t[ti+half]*rate)))
        if end-start<int(.5*rate):continue
        x=np.asarray(wave[start:end],float);n=fft.next_fast_len(2*len(x))
        rel=np.arange(len(x))/rate-(len(x)-1)/(2*rate);win=np.hanning(len(x))
        hz=fft.fftfreq(n,1/rate);band=(hz>=150)&(hz<=5000);bf=hz[band];distance=max(1,int(round(10/(rate/n))))
        for slope in SLOPES:
            rot=np.exp(-1j*np.pi*slope*rel*rel)*win
            power=np.abs(fft.fft(x*rot[:,None],n=n,axis=0)[band])**2
            broad=ndimage.uniform_filter1d(power,257,axis=0,mode='nearest')*257
            guard=ndimage.uniform_filter1d(power,11,axis=0,mode='nearest')*11
            floor=np.maximum((broad-guard)/(257-11),1e-20);ratio=power/floor
            margin=max(map(abs,mod_shifts(slope)))
            for ch in (0,1):
                ix=signal.find_peaks(ratio[:,ch],distance=distance)[0]
                if not len(ix):continue
                ix=ix[np.argsort(ratio[ix,ch])[-3:]]
                for i in ix:
                    fi=int(np.argmin(abs(f-bf[i])))
                    if fi<margin or fi>=len(f)-margin:continue
                    candidate=rt.candidate150.w.candidate(f,t,ch,slope,fi,ti,ratio[i,ch])
                    candidate['coherent_peak_ratio']=float(ratio[i,ch])
                    candidate['opposite_peak_ratio']=float(ratio[i,1-ch])
                    candidate['coherent_peak_hz']=float(bf[i])
                    pooled.append(candidate)
    selected=[]
    for c in sorted(pooled,key=lambda x:x['score'],reverse=True):
        if any(c['channel']==a['channel'] and abs((c['start']+c['end']-a['start']-a['end'])/2)<.2 and
               abs(c['frequencies'][half]-a['frequencies'][half])<35 for a in selected):continue
        selected.append(c)
        if len(selected)==limit:break
    return selected

def mod_shifts(slope):return rt.candidate150.w.shifts(slope)
