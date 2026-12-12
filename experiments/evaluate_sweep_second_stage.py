"""Grouped exploratory second-stage sweep classifier; no production integration."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,stereo_locator_adaptive as det,diagnose_track_hits_and_background as helper
from evaluate_sweep_speeds import make_chirp,SPEEDS,DIRECTIONS
from evaluate_sweep_two_branch import strict
from evaluate_sweep_channel import extract
from sweep_two_branch import branch_score
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';TRAIN=ROOT/'experiments/datasets/isd_expansion';TEST=ROOT/'experiments/datasets/urban_world_sweep_holdout';OUT=ART/'sweep_second_stage_comparison.json';CUT={'slow':3.6279054076382913,'fast':2.4082469928549255}

def features(c):
 t=np.asarray(c['times']);f=np.asarray(c['frequencies']);slope,intercept=np.polyfit(t-t[0],f,1);diff=np.diff(f);dist=float(np.abs(diff).sum());res=float(np.median(abs(f-(slope*(t-t[0])+intercept))));return [np.log1p(c['score']),np.log1p(len(t)*256/tr.RATE),np.log1p(abs(slope)),abs(f[-1]-f[0])/dist if dist else 0.,np.log1p(res),c['mean_prominence_db'],c['mean_channel_difference']]

def learn(X,y):
 X=np.asarray(X,float);y=np.asarray(y,float);mean=X.mean(axis=0);scale=X.std(axis=0);scale[scale<1e-6]=1.;z=(X-mean)/scale;z=np.c_[np.ones(len(z)),z];n0=(y==0).sum();n1=(y==1).sum();assert min(n0,n1)>0;weights=np.where(y==1,.5/n1,.5/n0)
 def objective(w):
  a=z@w;p=expit(a);loss=np.sum(weights*(np.logaddexp(0,a)-y*a))+.005*np.sum(w[1:]**2);grad=z.T@(weights*(p-y));grad[1:]+=.01*w[1:];return loss,grad
 fit=minimize(objective,np.zeros(z.shape[1]),jac=True,method='L-BFGS-B');assert fit.success,fit.message
 return {'mean':mean.tolist(),'scale':scale.tolist(),'weights':fit.x.tolist(),'train_positives':int(n1),'train_negatives':int(n0),'optimization_success':bool(fit.success)}
def predict(model,c):
 x=(np.array(features(c))-model['mean'])/model['scale'];return float(np.r_[1.,x]@model['weights'])
def setup(raw,freeze):
 tracks=extract(raw);ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];old=[i for i in ids if scores[i]>tr.BASE_CUT];slots=max(0,3-len(old));base=[c for c in tracks[:3] if c['score']>freeze['old_track_threshold']][:slots];used={id(c) for c in base};candidates=[]
 for c in tracks:
  if id(c) in used:continue
  branch,value=branch_score(c)
  if branch and value>CUT[branch]:candidates.append((value/CUT[branch],c))
 candidates.sort(key=lambda x:x[0],reverse=True);return tracks,base,candidates,bool(old or base),max(0,slots-len(base))
def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));m=json.loads((TRAIN/'manifest.json').read_text(encoding='utf8'));test=json.loads((TEST/'manifest.json').read_text(encoding='utf8'));X=[];y=[];ids_by_split={}
 for split in ('train','validation'):
  entries=[x for x in m['files'] if x['split']==split];ids_by_split[split]=[x['file'] for x in entries]
  if split=='validation':break
  for item in entries:
   p=TRAIN/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p);off=0;clip=audio[:8*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
   for cond in tr.COND:
    _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);tracks=extract(bg);negative=[]
    for c in tracks:
     branch,val=branch_score(c)
     if branch:negative.append((val/CUT[branch],c))
    for _,c in sorted(negative,key=lambda p:p[0],reverse=True)[:15]:X.append(features(c));y.append(0)
    for speed in SPEEDS:
     for direction in DIRECTIONS:
      raw,truth=make_chirp(clip,cond,freq,start,ch,speed,direction)
      for c in extract(raw):
       branch,value=branch_score(c)
       if branch and strict(c,truth):X.append(features(c));y.append(1)
   print('TRAIN',item['file'],flush=True)
 model=learn(X,y);print('FIT',model['train_positives'],model['train_negatives'],flush=True)
 valmax=[]; valdetails=[]
 for item in [x for x in m['files'] if x['split']=='validation']:
  p=TRAIN/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p)
  for off in (0,9,18):
   clip=audio[off*tr.RATE:(off+8)*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
   for cond in tr.COND:
    _,raw,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);_,base,candidates,alert,slots=setup(raw,freeze)
    if candidates and slots and not alert:valmax.append(max(predict(model,c) for _,c in candidates))
    valdetails.append({'file':item['file'],'offset':off,'condition':cond,'baseline_alert':alert,'eligible':len(candidates),'available':slots})
  print('VALIDATE',item['file'],flush=True)
 if not valmax:raise ValueError('No validation background candidates for operating threshold; cannot calibrate.')
 threshold=max(valmax);print('THRESHOLD',threshold,'background_candidates',len(valmax),flush=True)
 helper.DATA=TEST;rows=[]
 for item in test['files']:
  for off in (0,9,18):
   clip,digest,freq,start,ch=helper.get_case(item,off)
   for cond in tr.COND:
    cases=[('background',0.,0,None)]+[('chirp',speed,direction,make_chirp(clip,cond,freq,start,ch,speed,direction)) for speed in SPEEDS for direction in DIRECTIONS]
    for shape,speed,direction,payload in cases:
     if shape=='background':_,raw,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);truth=None
     else:raw,truth=payload
     _,base,candidates,ba,slots=setup(raw,freeze);first=[c for _,c in candidates[:slots]];second=[c for _,c in candidates if predict(model,c)>threshold][:slots]
     basehit=bool(truth and any(strict(c,truth) for c in base));
     def hit(v):return bool(basehit or (truth and any(strict(c,truth) for c in v)))
     rows.append({'source':item['id'],'offset':off,'condition':cond,'shape':shape,'speed':speed,'direction':direction,'base_alert':ba,'first_alert':bool(ba or first),'second_alert':bool(ba or second),'first_hit':hit(first),'second_hit':hit(second),'first_extra':len(first),'second_extra':len(second)})
  print('TEST_SITE',item['id'],flush=True)
 summary={}
 for speed in SPEEDS:
  for direction in DIRECTIONS:
   v=[x for x in rows if x['shape']=='chirp' and x['speed']==speed and x['direction']==direction];assert len(v)==63
   summary[f'{speed:.3f}_{direction:+d}']={'cases':len(v),'first_hits':sum(x['first_hit'] for x in v),'second_hits':sum(x['second_hit'] for x in v),'lost':sum(x['first_hit'] and not x['second_hit'] for x in v),'gained':sum(x['second_hit'] and not x['first_hit'] for x in v)}
 bg=[x for x in rows if x['shape']=='background'];assert len(bg)==63
 background={'cases':len(bg),'base_alerts':sum(x['base_alert'] for x in bg),'first_alerts':sum(x['first_alert'] for x in bg),'second_alerts':sum(x['second_alert'] for x in bg),'first_additional':sum(x['first_alert'] and not x['base_alert'] for x in bg),'second_additional':sum(x['second_alert'] and not x['base_alert'] for x in bg),'first_extra_track_cases':sum(x['first_extra']>0 for x in bg),'second_extra_track_cases':sum(x['second_extra']>0 for x in bg)}
 note='Post-hoc exploratory evaluation on previously inspected sites; NOT independent. Model trained on train-source synthetic strict matching candidate positives and unannotated uninjected background candidate negatives; apparent negatives may contain other sounds. Class-balanced regularized logistic model; validation-source threshold max of eligible candidate logits in zero-baseline-alert windows with slots, zero additions on these validation windows. Same common two-branch candidate eligibility and original score ranking; second-stage filters candidates (no reranking), original base retained, three-alert limit. Strict hit requires same-channel >=50% time coverage within 60 Hz and >=50% true slope with correct sign. Paired 0.9 s -25 dB synthetic injections; windows/conditions correlated.'
 OUT.write_text(json.dumps({'note':note,'features':['log_score','log_duration','log_abs_slope','direction','log_fit_residual','mean_prominence_db','mean_channel_difference'],'model':model,'threshold_logit':threshold,'validation_calibration_windows':len(valdetails),'validation_candidate_nonalert_windows':len(valmax),'training_recordings':ids_by_split['train'],'validation_recordings':ids_by_split['validation'],'summary':summary,'background':background,'rows':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('RESULT',json.dumps({'summary':summary,'background':background,'model_counts':[model['train_positives'],model['train_negatives']],'threshold':threshold}),flush=True)
if __name__=='__main__':main()
