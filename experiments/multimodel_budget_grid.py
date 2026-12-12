"""Paired zero-added-background development comparison; no production changes."""
import hashlib, sys, json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
import joblib

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import audit_weak_path as a
import weak_path_oracle as w
import multimodel_pilot as p
from evaluate_track_unified import unified_match

OUT=p.OUT/'budget_grid_v1'
OLD=tuple(w.SLOPES)
FINE=tuple(sorted(set(OLD+tuple(i*j for i in (200.,400.,800.,1200.) for j in (-1,1)))))
NAMES=('logistic','random_forest','gradient_boosting')

def analyze(raw,truth,shape,models,owned=lambda c:True):
 before=a.guard(raw)
 wave,_=a.det.read_audio(raw)
 f,t,z=w.spectrum(wave);ev=w.whiten(z)
 base_owned=sum(owned(c) for _,c in before)
 if truth is None: basehit=False
 elif shape=='chirp':basehit=a.hit(before,truth)
 else:basehit=any(unified_match(c,truth,shape,k!='old') for k,c in before)
 variants={}
 for name,slopes in (('old',OLD),('fine',FINE)):
  w.SLOPES=slopes
  cand,_=w.bank(ev,f,t)
  x=np.array([p.features(c,ev,z) for c in cand])
  scores={m:models[m].predict_proba(x)[:,1].tolist() if len(x) else [] for m in NAMES}
  hits=[bool(truth and (w.strict(c,truth) if shape=='chirp' else unified_match(c,truth,shape,True))) for c in cand]
  variants[name]=dict(scores=scores,hits=hits,owned=[bool(owned(c)) for c in cand])
 w.SLOPES=OLD
 return dict(base_count=len(before),base_owned=base_owned,base_hit=basehit,variants=variants)

def one(item):
 path=p.TRAIN/item['file']; assert a.sha(path)==item['sha256']
 audio=a.audio_from_file(path);clip=audio[:8*w.RATE];digest=item['sha256']
 rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:0'.encode()).digest()[:8],'big'))
 freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
 models={m:joblib.load(p.OUT/(m+'.joblib')) for m in NAMES}
 records=[]
 for snr in (-25.,-20.,-15.):
  for speed in (200.,800.):
   for direction in (1,-1):
    raw,truth=p.generate(clip,'none',freq,start,ch,speed,direction,snr)
    records.append(dict(shape='chirp',snr=snr,speed=speed,direction=direction,**analyze(raw,truth,'chirp',models)))
 for shape in ('tone','pulse_train'):
  raw,truth=p.build_at_snr(clip,shape,'none',freq,start,ch,-25.)
  records.append(dict(shape=shape,snr=-25.,**analyze(raw,truth,shape,models)))
 background=[]
 for off,lo,hi in a.windows(len(audio)/w.RATE):
  i=int(round(off*w.RATE));v=audio[i:i+8*w.RATE]
  pcm=(np.clip(v*(.95/max(abs(v).max(),1e-12)),-.98,.98)*32767).astype('<i2')
  own=lambda c:lo<=off+(c['start']+c['end'])/2<hi
  background.append(dict(offset=off,**analyze(a.tr.wav_bytes(pcm),None,'background',models,own)))
 print('REPLAY',item['file'],len(records),len(background),flush=True)
 return dict(source=item['file'],location=item['location_group'],sha256=digest,seconds=len(audio)/w.RATE,
             records=records,background=background)

def main():
 data=a.read(p.OUT/'candidates.json');prev=a.read(p.OUT/'results.json')
 assert prev['candidates_sha256']==a.sha(p.OUT/'candidates.json')
 for m in NAMES:assert prev['summary']['models'][m]['model_sha256']==a.sha(p.OUT/(m+'.joblib'))
 manifest=a.read(p.TRAIN/'manifest.json')
 items=[x for x in manifest['files'] if x['split']=='validation']
 assert len(items)==8 and {x['sha256'] for x in items}=={r['sha256'] for r in data['rows'] if r['split']=='validation'}
 with ProcessPoolExecutor(max_workers=3) as pool: rows=list(pool.map(one,items))
 bg=[b for r in rows for b in r['background']]
 baseline=sum(b['base_owned'] for b in bg)
 hours=sum(r['seconds'] for r in rows)/3600
 result=dict(background_recordings=len(rows),background_seconds=hours*3600,baseline_bg_alerts=baseline,
             threshold_source='same validation background; exploratory zero additional alerts, NOT independent',
             models={})
 for grid in ('old','fine'):
  for model in NAMES:
   scores=[s for b in bg if b['base_count']<3 for s in b['variants'][grid]['scores'][model]]
   assert scores
   cut=max(scores)
   def added(b):
    v=b['variants'][grid];order=sorted(range(len(v['scores'][model])),key=lambda i:v['scores'][model][i],reverse=True)
    return [i for i in order if v['scores'][model][i]>cut][:3-b['base_count']]
   extra_bg=sum(sum(b['variants'][grid]['owned'][i] for i in added(b)) for b in bg)
   assert extra_bg==0
   entry=dict(cut=cut,background_alerts=baseline+extra_bg,background_per_hour=(baseline+extra_bg)/hours,shapes={})
   for sh in ('chirp','tone','pulse_train'):
    for snr in ((-25.,-20.,-15.) if sh=='chirp' else (-25.,)):
     cases=[c for r in rows for c in r['records'] if c['shape']==sh and c['snr']==snr]
     def matched(c):return c['base_hit'] or any(c['variants'][grid]['hits'][i] for i in added(c))
     entry['shapes'][f'{sh}_{snr:g}']=dict(cases=len(cases),base_hits=sum(c['base_hit'] for c in cases),
       candidate_ceiling=sum(any(c['variants'][grid]['hits']) for c in cases),final_hits=sum(matched(c) for c in cases),
       gained=sum(matched(c) and not c['base_hit'] for c in cases),lost=sum(c['base_hit'] and not matched(c) for c in cases))
   result['models'][grid+'_'+model]=entry
 OUT.mkdir(parents=True,exist_ok=True)
 a.save(OUT/'replay.json',dict(protocol_sha256=a.sha(ROOT/'experiments/MULTIMODEL_BUDGET_GRID_PROTOCOL.md'),
                              model_results_sha256=a.sha(p.OUT/'results.json'),rows=rows))
 a.save(OUT/'results.json',dict(protocol_sha256=a.sha(ROOT/'experiments/MULTIMODEL_BUDGET_GRID_PROTOCOL.md'),
                               replay_sha256=a.sha(OUT/'replay.json'),summary=result))
 print('RESULT',json.dumps(result),flush=True)
if __name__=='__main__':main()
