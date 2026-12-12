import numpy as np
import stereo_track_group as grouping

def recall_features(wave, rate, candidate):
    """Combine existing evidence with coherent dechirp and binaural features."""
    from scipy import fft
    if rate != 22050:
        raise ValueError('experimental features require 22050 Hz')
    ts=np.asarray(candidate['times'],float); fs=np.asarray(candidate['frequencies'],float)
    a=max(0,int(ts[0]*rate)); b=min(len(wave),int(ts[-1]*rate))
    if len(ts)<5 or len(fs)!=len(ts) or b-a<int(.3*rate):
        raise ValueError('experimental candidate lacks a valid track')
    mid=(a+b-1)/(2*rate); rel=np.arange(a,b)/rate-mid
    center=float(np.interp(mid,ts,fs)); slope=float(np.polyfit(ts-ts[0],fs,1)[0])
    ch=0 if candidate['channel']=='left' else 1
    x=np.asarray(wave[a:b],float); window=np.hanning(len(x)); n=fft.next_fast_len(2*len(x))
    hz=fft.fftfreq(n,1/rate); mask=np.abs(hz)<=50.; h=hz[mask]
    best=None
    for ds in (-150.,-100.,-50.,0.,50.,100.,150.):
        rot=np.exp(-2j*np.pi*(center*rel+.5*(slope+ds)*rel*rel))
        spec=np.abs(fft.fft(x*(window*rot)[:,None],n=n,axis=0))[mask]
        floors=np.maximum(np.median(spec,axis=0),1e-12)
        i=int(np.argmax(spec[:,ch])); strength=float(spec[i,ch]/floors[ch])
        if best is None or strength>best[0]:
            best=(strength,ds,float(h[i]),float(spec[i,1-ch]/floors[1-ch]))
    peak,ds,off,other=best
    rot=np.exp(-2j*np.pi*((center+off)*rel+.5*(slope+ds)*rel*rel))
    coherence=[]
    for inds in np.array_split(np.arange(len(x)),4):
        wx=x[inds,ch]*np.hanning(len(inds));
        coherence.append(float(abs(np.sum(wx*rot[inds]))/(np.sum(abs(wx))+1e-12)))
    coherence=np.asarray(coherence)
    evidence=candidate['evidence']
    base=[float(evidence[k]) for k in ('energy','stereo','parallel','flat_margin','continuity')]
    return base+[float(np.log1p(peak)),float(np.log1p(other)),
                 float(np.log((peak+1e-12)/(other+1e-12))),float(np.mean(coherence)),
                 float(np.min(coherence)),float(np.std(coherence)),float(abs(ds)/150.),float(abs(off)/50.)]

def recall_add(events, scored_candidates, threshold):
    """Fill free slots using a separately calibrated scorer; never remove alerts."""
    from stereo_track_flat import suppress
    out=list(events)
    for score,candidate in sorted(scored_candidates,key=lambda x:x[0],reverse=True):
        if len(out)>=3 or score<=threshold:
            break
        if any(grouping.similar_trajectory(candidate,e['representative']) for e in out):
            continue
        event=dict(anchor=candidate,guard_kind=None,representative=candidate,
                   representative_is_guard=False,members=[candidate])
        if len(suppress(out+[event]))==len(out)+1:
            out.append(event)
    return out
