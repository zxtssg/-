"""Truth-free coherence, competing-slope and temporal context features for one track."""
import numpy as np
RATE=22050
FEATURES=('log_peak','log_opp_peak','log_peak_ratio','norm_slope','norm_freq',
          'coh','coh_other','coh_log_ratio','segment_min','segment_mean','segment_cv',
          'coh_vs_flat','coh_vs_opposite_slope','coh_vs_slope_neighbours','coh_vs_time_neighbours',
          'pre_coh','post_coh','relative_segment_min','relative_opp_segment_mean')
def _safe(v):return float(np.clip(v,-10.,10.))
def extract(wave,rate,c):
 if rate!=RATE:raise ValueError('unsupported rate')
 ch=('left','right').index(c['channel']);center=(float(c['start'])+float(c['end']))/2.;slope=float(c['slope_hz_s']);fc=float(c['coherent_peak_hz']);a=max(0,int(round(c['start']*rate)));b=min(len(wave),int(round(c['end']*rate)));x=np.asarray(wave[a:b],float)
 if len(x)<int(.65*rate):raise ValueError('short long-chirp candidate')
 tau=np.arange(a,b)/rate-center;win=np.hanning(len(x));phase=lambda slope_:np.exp(-2j*np.pi*(fc*tau+.5*slope_*tau*tau));rot=phase(slope)
 def coh(samples,weight,rotation):
  p=np.sum(samples*weight*rotation);return float(abs(p)/(np.sqrt(np.sum(samples*samples)*np.sum(weight*weight))+1e-15))
 main=coh(x[:,ch],win,rot);other=coh(x[:,1-ch],win,rot);chunks=[];others=[]
 for idx in np.array_split(np.arange(len(x)),4):
  v=np.hanning(len(idx));chunks.append(coh(x[idx,ch],v,rot[idx]));others.append(coh(x[idx,1-ch],v,rot[idx]))
 flat=coh(x[:,ch],win,phase(0.));opposite=coh(x[:,ch],win,phase(-slope));adj=max(coh(x[:,ch],win,phase(slope+80.)),coh(x[:,ch],win,phase(slope-80.)))
 def context(t0,t1):
  aa=min(len(wave),max(0,int(round(t0*rate))));bb=min(len(wave),max(0,int(round(t1*rate))));y=np.asarray(wave[aa:bb,ch],float)
  if len(y)<int(.45*rate):return 0.
  q=np.arange(aa,bb)/rate-center;rot2=np.exp(-2j*np.pi*(fc*q+.5*slope*q*q));return coh(y,np.hanning(len(y)),rot2)
 pre=context(c['start']-.75,c['start']-.05);post=context(c['end']+.05,c['end']+.75);eps=1e-7;chunks=np.asarray(chunks);others=np.asarray(others);peak=float(c['coherent_peak_ratio']);opp=float(c['opposite_peak_ratio'])
 vals=[np.log1p(peak),np.log1p(opp),np.log((peak+eps)/(opp+eps)),abs(slope)/1200.,fc/5000.,main,other,np.log((main+eps)/(other+eps)),float(chunks.min()),float(chunks.mean()),float(chunks.std()/(chunks.mean()+eps)),np.log((main+eps)/(flat+eps)),np.log((main+eps)/(opposite+eps)),np.log((main+eps)/(adj+eps)),np.log((main+eps)/(max(pre,post)+eps)),pre,post,float(chunks.min()/(chunks.mean()+eps)),float(others.mean()/(chunks.mean()+eps))]
 vals=np.asarray([_safe(v) for v in vals],float);assert len(vals)==len(FEATURES) and np.isfinite(vals).all();return vals


def encode(X):
 """Within-window rank context, derived from the first 100 blind candidates."""
 X=np.asarray(X,float)
 if X.ndim!=2 or X.shape[1]!=len(FEATURES) or not len(X):raise ValueError('expected nonempty candidate features')
 ref=X[:100];q25=np.quantile(ref,.25,axis=0);mid=np.quantile(ref,.5,axis=0);q75=np.quantile(ref,.75,axis=0);floor=.05*np.maximum(abs(mid),.01)+.001;relative=np.clip((X-mid)/(q75-q25+floor),-8.,8.);out=np.column_stack([X,relative]);assert np.isfinite(out).all();return out
