"""Location-separated candidate-model pilot; no production integration."""
import hashlib, json, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
import joblib
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import audit_weak_path as a
import weak_path_oracle as w
from evaluate_sweep_snr import generate
from evaluate_sweep_speeds import coverage
from isd_weak_stage1_diagnosis import build_at_snr

OUT=ROOT/'experiments/adaptive_study/multimodel_pilot'
TRAIN=a.DATA/'isd_expansion'
SEED=20261210
def features(c,ev,z):
 s=w.supported(ev,z,c)
 return [c['score'],abs(c['slope_hz_s']),s['peak_support_fraction'],
         s['longest_unsupported_frames'],s['mean_abs_peak_offset_hz'],
         s['strongest5_positive_fraction'],c['score']-s['zero_slope_score'],
         c['score']-(s['best_parallel_decoy_score'] if s['best_parallel_decoy_score'] is not None else c['score'])]
def extract(pcm,truth=None,negative=False):
 f,t,z=w.spectrum(pcm.astype(float)/32768); ev=w.whiten(z); top,_=w.bank(ev,f,t)
 result=[]
 for c in top:
  cov=coverage(c,truth,True)[1] if truth else 0.
  hit=bool(truth and w.strict(c,truth))
  label=1 if hit else (0 if negative or cov<.2 else None)
  result.append({'x':features(c,ev,z),'label':label,'hit':hit})
 return result
def make_record(item):
 path=TRAIN/item['file']
 assert a.sha(path)==item['sha256']
 audio=a.audio_from_file(path);digest=item['sha256'];clip=audio[:8*w.RATE]
 rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:0'.encode()).digest()[:8],'big'))
 freq=float(rng.uniform(450,3900)); start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
 records=[]
 for snr in (-25.,-20.,-15.):
  for speed in (200.,800.):
   for direction in (1,-1):
    raw,truth=generate(clip,'none',freq,start,ch,speed,direction,snr)
    wave,_=a.det.read_audio(raw);pcm=(wave*32768).astype('<i2')
    records.append(dict(shape='chirp',snr=snr,speed=speed,direction=direction,candidates=extract(pcm,truth)))
 for shape in ('tone','pulse_train'):
  raw,truth=build_at_snr(clip,shape,'none',freq,start,ch,-25.)
  wave,_=a.det.read_audio(raw)
  records.append(dict(shape=shape,snr=-25.,candidates=extract((wave*32768).astype('<i2'),negative=True)))
 bg=[]
 for off,lo,hi in a.windows(len(audio)/w.RATE):
  i=int(round(off*w.RATE));v=audio[i:i+8*w.RATE]
  pcm=(np.clip(v*(.95/max(abs(v).max(),1e-12)),-.98,.98)*32767).astype('<i2')
  f,t,z=w.spectrum(pcm.astype(float)/32768);ev=w.whiten(z);top,_=w.bank(ev,f,t)
  for c in top:
   if lo<=off+(c['start']+c['end'])/2<hi:
    bg.append({'x':features(c,ev,z),'label':0})
 print('DATA',item['split'],item['file'],'candidates',sum(len(r['candidates']) for r in records),len(bg),flush=True)
 return dict(file=item['file'],location=item['location_group'],sha256=digest,split=item['split'],
             seconds=len(audio)/w.RATE,records=records,background=bg)

def main():
 OUT.mkdir(parents=True,exist_ok=True)
 manifest=a.read(TRAIN/'manifest.json')
 items=[x for x in manifest['files'] if x['split'] in ('train','validation')]
 assert {x['location_group'] for x in items if x['split']=='train'}.isdisjoint({x['location_group'] for x in items if x['split']=='validation'})
 with ProcessPoolExecutor(max_workers=3) as p: rows=list(p.map(make_record,items))
 a.save(OUT/'candidates.json',dict(protocol_sha256=a.sha(ROOT/'experiments/MULTIMODEL_PILOT_FREEZE.md'),rows=rows))
 train=[r for r in rows if r['split']=='train'];val=[r for r in rows if r['split']=='validation']
 training=[c for r in train for rec in r['records'] for c in rec['candidates'] if c['label'] is not None]+[c for r in train for c in r['background']]
 X=np.array([c['x'] for c in training]); y=np.array([c['label'] for c in training])
 assert len(np.unique(y))==2
 models={'logistic':make_pipeline(StandardScaler(),LogisticRegression(class_weight='balanced',max_iter=1000,random_state=SEED)),
         'random_forest':RandomForestClassifier(n_estimators=150,max_depth=6,min_samples_leaf=5,class_weight='balanced',n_jobs=1,random_state=SEED),
         'gradient_boosting':HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=7,l2_regularization=1,random_state=SEED)}
 summary={'train_recordings':len(train),'validation_recordings':len(val),'train_candidates':len(y),
          'positive_candidates':int(y.sum()),'negative_candidates':int((1-y).sum()),'models':{}}
 for name,model in models.items():
  s=time.perf_counter();model.fit(X,y);train_s=time.perf_counter()-s
  joblib.dump(model,OUT/(name+'.joblib'))
  model=joblib.load(OUT/(name+'.joblib'))
  def scores(c):
   return model.predict_proba(np.asarray([i['x'] for i in c]))[:,1] if c else np.array([])
  bgtrain=[c for r in train for c in r['background']]
  cut=float(scores(bgtrain).max())
  s=time.perf_counter(); bgval=sum(int((scores(r['background'])>cut).sum()) for r in val); infer_s=time.perf_counter()-s
  ss={}
  for snr in (-25.,-20.,-15.):
   cases=[rec for r in val for rec in r['records'] if rec['shape']=='chirp' and rec['snr']==snr]
   ss[str(snr)]={'cases':len(cases),'candidate_ceiling':sum(any(c['hit'] for c in rec['candidates']) for rec in cases),
    'hits':sum(any(c['hit'] and score>cut for c,score in zip(rec['candidates'],scores(rec['candidates']))) for rec in cases)}
  hours=sum(r['seconds'] for r in val)/3600
  summary['models'][name]=dict(cut=cut,train_s=train_s,validation_background_candidates=bgval,
                               model_sha256=a.sha(OUT/(name+'.joblib')),
                               validation_hours=hours,background_per_hour=bgval/hours,
                               background_inference_s=infer_s,snr=ss)
  print('MODEL',name,json.dumps(summary['models'][name]),flush=True)
 a.save(OUT/'results.json',dict(protocol_sha256=a.sha(ROOT/'experiments/MULTIMODEL_PILOT_FREEZE.md'),
                                candidates_sha256=a.sha(OUT/'candidates.json'),summary=summary))
 print('DONE',json.dumps(summary),flush=True)
if __name__=='__main__':main()
