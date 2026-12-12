"""Experimental stereo spectrogram ridge baseline; no application integration."""
import numpy as np
from scipy import ndimage, signal

RATE=22050
NFFT=1024
HOP=256

def tracks(audio, rate=RATE):
    """Return up to three time-frequency connected ridges, with an uncalibrated score."""
    audio=np.asarray(audio,dtype=float)
    if audio.ndim!=2 or audio.shape[1]!=2 or not np.isfinite(audio).all():
        raise ValueError('expected finite stereo samples')
    if len(audio)<NFFT or rate!=RATE: raise ValueError('unsupported sample rate or duration')
    f,t,z=signal.stft(audio.T,rate,nperseg=NFFT,noverlap=NFFT-HOP,boundary=None,padded=False,axis=-1)
    magnitude=np.abs(z); peak=np.max(magnitude,axis=0)
    background=ndimage.median_filter(peak,size=(31,1),mode='nearest')
    contrast=20*np.log10((peak+1e-8)/(background+1e-8))
    diff=np.abs(magnitude[0]-magnitude[1])/(magnitude[0]+magnitude[1]+1e-9)
    # Follow only local maxima: 8-connected ridges can move one FFT bin/frame.
    maxima=peak>=ndimage.maximum_filter1d(peak,size=3,axis=0,mode='nearest')
    active=(f[:,None]>=150)&(f[:,None]<=5000)&maxima&(contrast>=4.5)&(diff>=.15)&(peak>max(float(np.median(peak))*1.3,1e-5))
    labels,count=ndimage.label(active,structure=np.ones((3,3),dtype=int));found=[]
    for k,bounds in enumerate(ndimage.find_objects(labels,max_label=count),start=1):
        if bounds is None: continue
        fi,ti=np.nonzero(labels[bounds]==k);fi+=bounds[0].start;ti+=bounds[1].start
        unique=np.unique(ti)
        if len(unique)<5: continue
        # One spectral peak per frame prevents a wide component dominating.
        ids=[np.flatnonzero(ti==j)[np.argmax(peak[fi[ti==j],ti[ti==j]])] for j in unique]
        ff=fi[ids];tt=ti[ids];ch=0 if magnitude[0,ff,tt].sum()>=magnitude[1,ff,tt].sum() else 1
        meanprom=float(np.mean(contrast[ff,tt]));meanside=float(np.mean(diff[ff,tt]));duration=(tt[-1]-tt[0]+1)*HOP/rate
        # Prespecified rule; threshold calibrated on training background only.
        score=float(duration*meanprom*(.5+.5*meanside))
        found.append({'start':float(t[tt[0]]),'end':float(t[tt[-1]]),'channel':('left','right')[ch],
                      'times':t[tt].tolist(),'frequencies':f[ff].tolist(),'score':score,
                      'support_frames':len(unique),'mean_prominence_db':meanprom,'mean_channel_difference':meanside})
    found.sort(key=lambda x:x['score'],reverse=True)
    return found  # Diagnostic copy only: expose every sorted candidate.

def is_chirp_hit(track, truth):
    """Require at least 3 ridge points near the true time-varying chirp."""
    if track['channel']!=truth['channel']: return False
    t=np.asarray(track['times']);f=np.asarray(track['frequencies']);inside=(t>=truth['start'])&(t<=truth['end'])
    expected=truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(t-truth['start'])/(truth['end']-truth['start'])
    return bool(np.sum(inside & (np.abs(f-expected)<=60))>=3)

