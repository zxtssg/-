import numpy as np
import stereo_track_runtime as rt
from . import generator as gen,proto

def chirplet_features(wave,rate,z,ev,c,score_cache):
    """14 measured features; never uses source identity or injected truth."""
    mod=rt.candidate150;ch=0 if c['channel']=='left' else 1;key=(ch,c['slope_hz_s'])
    if key not in score_cache:score_cache[key]=mod.w.score_map(ev[ch],c['slope_hz_s'])
    c['score']=float(score_cache[key][c['fi'],c['ti']]);c['evidence']=mod.evidence(c,ev,z)
    a=max(0,int(round(c['times'][0]*rate)));b=min(len(wave),int(round(c['times'][-1]*rate)))
    if b-a<int(.3*rate):raise ValueError('short candidate')
    x=np.asarray(wave[a:b],float);rel=np.arange(len(x))/rate-(len(x)-1)/(2*rate)
    rot=np.exp(-2j*np.pi*(c['coherent_peak_hz']*rel+.5*c['slope_hz_s']*rel*rel))
    vals=[];other=[]
    for inds in np.array_split(np.arange(len(x)),4):
        win=np.hanning(len(inds));xx=x[inds,ch]*win;yy=x[inds,1-ch]*win
        vals.append(float(abs(np.sum(xx*rot[inds]))/(np.sum(abs(xx))+1e-12)))
        other.append(float(abs(np.sum(yy*rot[inds]))/(np.sum(abs(yy))+1e-12)))
    vals=np.asarray(vals);peak=c['coherent_peak_ratio'];opp=c['opposite_peak_ratio']
    out=[float(c['evidence'][k]) for k in ('energy','stereo','parallel','flat_margin','continuity')]
    out += [float(np.log1p(peak)),float(np.log1p(opp)),float(np.log((peak+1e-12)/(opp+1e-12))),
            float(vals.mean()),float(vals.min()),float(vals.std()),float(abs(c['slope_hz_s'])/1200.),
            float(c['coherent_peak_hz']/5000.),float(min(other))]
    assert len(out)==14 and np.isfinite(out).all()
    return out
