"""Experimental, truth-free within-track frequency separation.

This module does not detect independent sound-source identity. It only runs
when the existing pipeline has an eligible event and a spare output slot.
"""
import numpy as np
from scipy import signal, fft

MIN_SEP_HZ=25.0
MAX_SEP_HZ=80.0
MIN_SECOND_RATIO=0.60
MIN_PEAK_TO_MEDIAN=6.0
MIN_HALF_TO_MEDIAN=3.5
SLOPE_SPAN=150
SLOPE_STEP=15


def _spectrum(x, rel, fc, slope):
    n=fft.next_fast_len(4*len(x))
    hz=fft.fftfreq(n,1/22050)
    mask=(hz>=-125)&(hz<=125)
    h=hz[mask]
    rot=np.exp(-2j*np.pi*(fc*rel+.5*slope*rel*rel))
    a=np.abs(fft.fft(x*np.hanning(len(x))*rot,n=n))[mask]
    ix=np.argsort(h)
    return h[ix],a[ix]


def _peaks(h,a):
    if len(a)<3:return []
    df=h[1]-h[0]
    idx=signal.find_peaks(a,distance=max(1,round(8/df)))[0]
    return sorted(idx,key=lambda i:a[i],reverse=True)


def _half_support(x, rel, fc, slope, offsets):
    cut=len(x)//2
    for xpart,rpart in ((x[:cut],rel[:cut]),(x[cut:],rel[cut:])):
        h,a=_spectrum(xpart,rpart,fc,slope)
        med=float(np.median(a))+1e-12
        for off in offsets:
            mask=np.abs(h-off)<=5
            if not mask.any() or float(np.max(a[mask]))/med<MIN_HALF_TO_MEDIAN:
                return False
    return True


def estimate_pair(wave, track, rate=22050):
    """Find two persistent narrow peaks in the dechirped track, without truth."""
    if rate!=22050:return None
    times=np.asarray(track.get('times',[]),float)
    freq=np.asarray(track.get('frequencies',[]),float)
    if len(times)<5 or len(freq)!=len(times):return None
    start=max(0,int(times[0]*rate));end=min(len(wave),int(times[-1]*rate))
    if end-start<int(.30*rate):return None
    mid=(start+end-1)/(2*rate)
    rel=np.arange(start,end)/rate-mid
    slope=float(np.polyfit(times-times[0],freq,1)[0])
    if abs(slope)<100:return None
    fc=float(np.interp(mid,times,freq))
    ch=0 if track.get('channel')=='left' else 1
    x=np.asarray(wave[start:end,ch],float)
    best=None
    for ds in range(-SLOPE_SPAN,SLOPE_SPAN+1,SLOPE_STEP):
        h,a=_spectrum(x,rel,fc,slope+ds)
        val=float(np.max(a))
        if best is None or val>best[0]:best=(val,ds,h,a)
    _,ds,h,a=best
    if abs(ds)==SLOPE_SPAN:return None
    idx=_peaks(h,a)
    if len(idx)<2:return None
    i,j=idx[:2]
    strongest=float(a[i]); second=float(a[j])
    floor=float(np.median(a))+1e-12
    sep=abs(float(h[i]-h[j]))
    if not MIN_SEP_HZ<=sep<=MAX_SEP_HZ:return None
    if second/max(strongest,1e-12)<MIN_SECOND_RATIO:return None
    if second/floor<MIN_PEAK_TO_MEDIAN:return None
    lo,hi=sorted((i,j));valley=float(np.min(a[lo:hi+1]))
    if valley/max(second,1e-12)>.5:return None
    offsets=[float(h[i]),float(h[j])]
    slope_fit=slope+ds
    if not _half_support(x,rel,fc,slope_fit,offsets):return None
    return {'mid':mid,'frequencies':[fc+x for x in offsets],
            'slope':slope_fit,'second_to_median':second/floor,
            'second_ratio':second/max(strongest,1e-12),'separation':sep}


def _retune(track,mid,frequency,slope):
    c=dict(track)
    times=np.asarray(c['times'],float).copy()
    c['times']=times
    c['frequencies']=frequency+slope*(times-mid)
    c['slope_hz_s']=float(slope)
    c['frequency_hz']=float(np.median(c['frequencies']))
    c['dechirp_pair']=True
    return c


def refine_events(wave, rate, events):
    """Retain existing events, refine a pair only when an output slot is free."""
    if len(events)>=3:return events
    result=list(events)
    for idx,event in enumerate(events):
        if len(result)>=3:break
        track=event['representative']
        estimate=estimate_pair(wave,track,rate)
        if estimate is None:continue
        primary=_retune(track,estimate['mid'],estimate['frequencies'][0],estimate['slope'])
        secondary=_retune(track,estimate['mid'],estimate['frequencies'][1],estimate['slope'])
        # Do not duplicate a track already represented by another event.
        from stereo_track_group import similar_trajectory
        if any(similar_trajectory(secondary,other['representative'],max_distance=15.)
               for k,other in enumerate(result) if k!=idx):
            continue
        new=dict(event)
        new['representative']=primary
        new['representative_is_guard']=False
        result[idx]=new
        result.append({'anchor':secondary,'guard_kind':None,
                       'representative':secondary,'representative_is_guard':False,
                       'members':[secondary]})
    return result
