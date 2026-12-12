"""Calibrated weak-event comparison on ISD train/validation only; never opens test WAVs."""
from pathlib import Path
import hashlib,io,json,sys,wave
import numpy as np
from scipy import signal
from scipy.optimize import minimize
from scipy.special import expit
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'));sys.path.insert(0,str(ROOT/'experiments'))
import stereo_locator_adaptive as det,stereo_adaptive_ranker as ranker
from generate_ihta_low_alert_cases import audio_from_file
from evaluate_real_stereo import hit
RATE=22050;COND=('none','left_055','right_055');SHAPES=('tone','pulse_train','chirp');ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/isd_expansion'
BASE=json.loads((ART/'model.json').read_text(encoding='utf8'));BASE_CUT=float(BASE['threshold'])

def wav_bytes(pcm):
 b=io.BytesIO()
 with wave.open(b,'wb') as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(RATE);w.writeframes(np.asarray(pcm,dtype='<i2').tobytes())
 return b.getvalue()
def build(x,source,offset,shape,condition,freq,start,channel):
 t=np.arange(len(x))/RATE;dur=.9;end=start+dur;local=np.clip(t-start,0,dur);env=np.clip(np.minimum((t-start)/.06,(end-t)/.06),0,1)
 f0=max(250.,freq-600);f1=min(4800.,freq+600)
 if shape=='tone': temp=env*np.sin(2*np.pi*freq*t)
 elif shape=='pulse_train':
  gate=np.zeros(len(t))
  for k in range(6):
   a=start+k*.14;b=a+.075;gate=np.maximum(gate,np.clip(np.minimum((t-a)/.008,(b-t)/.008),0,1))
  temp=gate*np.sin(2*np.pi*freq*t)
 elif shape=='chirp':temp=env*np.sin(2*np.pi*(f0*local+.5*(f1-f0)*local**2/dur))
 else:raise ValueError(shape)
 a=int(start*RATE);b=min(len(x),int(end*RATE));noise=float(np.sqrt(np.mean(x[a:b,channel]**2)));rms=float(np.sqrt(np.mean(temp[a:b]**2)))
 if min(noise,rms)<1e-9:raise ValueError('silent clip/window')
 amp=noise*10**(-25/20)/rms;z=x.copy();z[:,channel]+=amp*temp
 scale=.95/max(float(np.max(np.abs(x))),float(np.max(np.abs(z))),1e-12);gain=np.ones(2)
 if condition=='left_055':gain[0]=.55
 if condition=='right_055':gain[1]=.55
 bgpcm=(np.clip(x*scale*gain,-.98,.98)*32767).astype('<i2');sigpcm=(np.clip(z*scale*gain,-.98,.98)*32767).astype('<i2')
 measured=20*np.log10((np.sqrt(np.mean((sigpcm[a:b,channel].astype(float)-bgpcm[a:b,channel].astype(float))**2))+1e-12)/(np.sqrt(np.mean(bgpcm[a:b,channel].astype(float)**2))+1e-12))
 if not np.isfinite(measured) or abs(measured+25)>1:raise ValueError(f'PCM16 SNR out of tolerance: {measured:.3f}')
 truth={'start':start,'end':end,'frequency_hz':freq,'channel':('left','right')[channel],'frequency_min_hz':f0,'frequency_max_hz':f1,'snr_db':float(measured)}
 return wav_bytes(sigpcm),wav_bytes(bgpcm),truth

def is_hit(c,t,shape):
 if c['channel']!=t['channel'] or c['end']<t['start'] or c['start']>t['end']:return False
 f=c['frequency_hz']
 if shape!='chirp':return abs(f-t['frequency_hz'])<=45
 lo=max(c['start'],t['start']);hi=min(c['end'],t['end']);dur=t['end']-t['start']
 f_lo=t['frequency_min_hz']+(t['frequency_max_hz']-t['frequency_min_hz'])*(lo-t['start'])/dur
 f_hi=t['frequency_min_hz']+(t['frequency_max_hz']-t['frequency_min_hz'])*(hi-t['start'])/dur
 return f_lo-60<=f<=f_hi+60

def time_features(audio,c):
 ch=0 if c['channel']=='left' else 1;lo=max(0,int((c['start']-.12)*RATE));hi=min(len(audio),int((c['end']+.12)*RATE));seg=audio[lo:hi,ch]
 if len(seg)<512:return [0.,0.,0.]
 f,t,z=signal.stft(seg,RATE,nperseg=512,noverlap=384,boundary=None);mag=np.abs(z);band=(f>=max(150,c['frequency_hz']-350))&(f<=min(5000,c['frequency_hz']+350))
 if not band.any() or mag.shape[1]<3:return [0.,0.,0.]
 q=mag[band];e=np.sqrt(np.mean(q*q,axis=0)); peaks=f[band][np.argmax(q,axis=0)];variation=float(np.std(e)/(np.mean(e)+1e-9))
 if np.std(peaks)<1e-9:return [min(variation,5.),0.,0.]
 slope=float(np.polyfit(t,peaks,1)[0]);corr=float(np.corrcoef(t,peaks)[0,1]);return [min(variation,5.),float(np.clip(slope/2000,-3,3)),abs(corr) if np.isfinite(corr) else 0.]
def vector(c,a):return np.r_[ranker.features(c),time_features(a,c)]
def generate():
 manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));rows=[];source_records=[];snrs=[]
 allowed=[q for q in manifest['files'] if q['split'] in ('train','validation')]
 assert len(allowed)==24 and not any(q['split']=='test' for q in allowed)
 groups={s:set() for s in ('train','validation')}
 for item in allowed:
  p=DATA/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256']
  groups[item['split']].add((item['city'],item['location_group']));audio=audio_from_file(p);source_records.append({'sha256':digest,'split':item['split'],'city':item['city'],'location_group':item['location_group']})
  for offset in (0,9,18):
   x=audio[offset*RATE:(offset+8)*RATE];assert len(x)==8*RATE
   seed=int.from_bytes(hashlib.sha256(f"isd-calibrated-v1:{digest}:{offset}".encode()).digest()[:8],'big');rng=np.random.default_rng(seed);freq=float(rng.uniform(450,3900));start=float(rng.uniform(2.,5.7));channel=int(rng.integers(0,2))
   for cond in COND:
    for shape in SHAPES:
     raw,bgraw,truth=build(x,digest,offset,shape,cond,freq,start,channel);snrs.append(truth['snr_db'])
     lists=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48);signal_audio,_=det.read_audio(raw)
     feats=[vector(c,signal_audio).tolist() for c in pool];labs=[int(is_hit(c,truth,shape)) for c in pool]
     rows.append({'source':digest,'split':item['split'],'city':item['city'],'location_group':item['location_group'],'offset':offset,'condition':cond,'shape':shape,'features':feats,'labels':labs,'base_scores':ranker.scores(pool,BASE),'truth':truth})
    # Exactly one paired natural background for each clip/condition.
    ls=det.candidate_lists(bgraw,profile='sensitive',limit=24);bp=det.pool(ls['original'],ls['adjusted'],max_candidates=48);ba,_=det.read_audio(bgraw)
    rows.append({'source':digest,'split':item['split'],'city':item['city'],'location_group':item['location_group'],'offset':offset,'condition':cond,'shape':'background','features':[vector(c,ba).tolist() for c in bp],'labels':[0]*len(bp),'base_scores':ranker.scores(bp,BASE),'truth':None})
  print('SOURCE_CASES_READY',item['city'],item['location_group'],Path(item['file']).name,item['split'],flush=True)
 assert groups['train'].isdisjoint(groups['validation'])
 return manifest,source_records,rows,snrs,groups

def fit(rows,alpha):
 xx=[];yy=[]
 for row in rows:
  if row['split']!='train':continue
  for v,y in zip(row['features'],row['labels']):xx.append(v);yy.append(y)
 x=np.asarray(xx,dtype=float);y=np.asarray(yy,dtype=float)
 if len(x)==0 or len(set(y))<2:raise ValueError('need positive and negative training candidates')
 mean=x.mean(0);scale=x.std(0);scale[scale<1e-8]=1.;z=(x-mean)/scale;w=np.where(y==1,.5/max(1,int(y.sum())),.5/max(1,int((y==0).sum())))
 def objective(v):
  s=z@v[:-1]+v[-1];res=w*(expit(s)-y);loss=float(np.sum(w*(np.logaddexp(0,s)-y*s))+.5*alpha*np.dot(v[:-1],v[:-1]));return loss,np.r_[z.T@res+alpha*v[:-1],res.sum()]
 opt=minimize(objective,np.zeros(x.shape[1]+1),jac=True,method='L-BFGS-B',options={'maxiter':700,'ftol':1e-10})
 if not opt.success:raise RuntimeError(opt.message)
 return {'version':'isd-temporal-v1','features':list(ranker.FEATURES)+['energy_variation','frequency_slope','frequency_trend_strength'],'mean':mean.tolist(),'scale':scale.tolist(),'weights':opt.x[:-1].tolist(),'bias':float(opt.x[-1]),'alpha':alpha,'training_candidate_count':len(y),'training_positive_count':int(y.sum())}
def scores(row,model):
 if not row['features']:return []
 x=np.asarray(row['features']);return expit(((x-np.asarray(model['mean']))/np.asarray(model['scale']))@np.asarray(model['weights'])+model['bias']).tolist()
def evaluate(rows,model,cut):
 out={}
 for cond in COND:
  out[cond]={}
  for shape in (*SHAPES,'background'):
   gg=[q for q in rows if q['condition']==cond and q['shape']==shape];hits=oracle=top3=alerts=0
   for q in gg:
    sc=q['base_scores'] if model is None else scores(q,model);ix=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];cand=[i for i in ix if sc[i]>cut]
    if shape=='background':alerts+=bool(cand)
    else:
     oracle+=any(q['labels']);top3+=any(q['labels'][i] for i in ix);hits+=any(q['labels'][i] for i in cand)
   out[cond][shape]={'cases':len(gg),'pool_hits':oracle,'top3_hits':top3,'final_hits':hits,'background_alerts':alerts}
 return out
def main():
 manifest,sources,rows,snrs,groups=generate();train=[q for q in rows if q['split']=='train'];val=[q for q in rows if q['split']=='validation'];basev=evaluate(val,None,BASE_CUT);budget={c:basev[c]['background']['background_alerts'] for c in COND}
 trials=[]
 for alpha in (.0001,.001,.01):
  model=fit(rows,alpha);vals=sorted({s for q in val if q['shape']=='background' for s in scores(q,model)})+[1.1];
  for cut in vals:
   res=evaluate(val,model,cut)
   if all(res[c]['background']['background_alerts']<=budget[c] for c in COND):
    weak=sum(res[c][sh]['final_hits'] for c in COND for sh in SHAPES);total=sum(res[c][sh]['final_hits'] for c in COND for sh in SHAPES)
    trials.append((weak,total,-sum(res[c]['background']['background_alerts'] for c in COND),cut,alpha,model,res))
 if not trials:raise ValueError('no threshold satisfies background budget')
 _,_,_,cut,alpha,model,valres=max(trials,key=lambda q:q[:5]);baseval=evaluate(val,None,BASE_CUT)
 from collections import Counter
 calib={'count':len(snrs),'min_db':float(min(snrs)),'max_db':float(max(snrs)),'mean_db':float(np.mean(snrs)),'max_abs_error_db':float(max(abs(x+25) for x in snrs))}
 output={'note':'Only train/validation WAVs were opened. Test audio was not read or evaluated. Clips within a source are correlated; synthetic -25 dB signals are not natural annotated clues.','data':'ISD v1.0.1-alpha','source_groups':{k:len(v) for k,v in groups.items()},'sources':sources,'source_count':len(sources),'case_count':len(rows),'synthetic_target_snr':calib,'target_shapes':list(SHAPES),'threshold_background_budget_per_condition':budget,'baseline_threshold':BASE_CUT,'chosen_alpha':alpha,'temporal_threshold':cut,'baseline_validation':baseval,'temporal_validation':valres,'temporal_model':model,'details':rows}
 out=ART/'isd_weak_train_validation.json'
 if out.exists():raise FileExistsError(out)
 out.write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print('CALIBRATION',calib,'SOURCES',len(sources),'GROUPS',output['source_groups'],'budget',budget,'alpha',alpha,'cut',cut)
 for cond in COND:
  for shape in (*SHAPES,'background'):print(cond,shape,'A',baseval[cond][shape],'B',valres[cond][shape])
if __name__=='__main__':main()
