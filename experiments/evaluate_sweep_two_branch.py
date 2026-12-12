"""Paired speed-specific sweep evaluation; training-background calibration."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,stereo_locator_adaptive as det,diagnose_track_hits_and_background as helper
from evaluate_sweep_speeds import make_chirp,coverage,SPEEDS,DIRECTIONS
from evaluate_sweep_channel import sweep_score,extract
from sweep_fast_gate import sweep_gate_score
from sweep_two_branch import branch_score
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_sweep_holdout';TRAIN=ROOT/'experiments/datasets/isd_expansion';OUT=ART/'sweep_two_branch_development.json'

def strict(c,truth):
 n,cov=coverage(c,truth,True)
 if cov<.5:return False
 t=np.asarray(c['times']);f=np.asarray(c['frequencies']);inside=(t>=truth['start'])&(t<=truth['end'])
 if inside.sum()<5:return False
 target=(truth['frequency_end_hz']-truth['frequency_start_hz'])/(truth['end']-truth['start']);slope=float(np.polyfit(t[inside]-t[inside][0],f[inside],1)[0])
 return slope*target>0 and abs(slope)>=abs(target)*.5

def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'))
 for p,h in freeze['hashes'].items():assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h
 train=json.loads((TRAIN/'manifest.json').read_text(encoding='utf8'));cal={'slow':[],'fast':[]}
 for item in [x for x in train['files'] if x['split']=='train']:
  p=TRAIN/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p)
  for off in (0,9,18):
   clip=audio[off*tr.RATE:(off+8)*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
   for cond in tr.COND:
    _,raw,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);v={'slow':0.,'fast':0.}
    for c in extract(raw):
     branch,score=branch_score(c)
     if branch:v[branch]=max(v[branch],score)
    for branch in cal:cal[branch].append(v[branch])
  print('CALIBRATE',item['file'],flush=True)
 assert all(len(x)==144 for x in cal.values());cut={k:max(v) for k,v in cal.items()};assert min(cut.values())>0;print('CUTS',json.dumps(cut),flush=True)
 manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));helper.DATA=DATA;rows=[]
 for item in manifest['files']:
  for off in (0,9,18):
   clip,digest,freq,start,ch=helper.get_case(item,off)
   for cond in tr.COND:
    cases=[('background',0.,0,None)]
    for speed in SPEEDS:
     for direction in DIRECTIONS:cases.append(('chirp',speed,direction,make_chirp(clip,cond,freq,start,ch,speed,direction)))
    for shape,speed,direction,payload in cases:
     if shape=='background':_,raw,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);truth=None
     else:raw,truth=payload
     tracks=extract(raw);ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);sc=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];old=[i for i in ids if sc[i]>tr.BASE_CUT];slots=max(0,3-len(old));base=[c for c in tracks[:3] if c['score']>freeze['old_track_threshold']][:slots];basealert=bool(old or base);basehit=bool(truth and any(strict(c,truth) for c in base));used={id(c) for c in base};remaining=max(0,slots-len(base))
     ungated=sorted((c for c in tracks if id(c) not in used and sweep_score(c)>freeze['threshold']),key=sweep_score,reverse=True)[:remaining]
     gated=sorted((c for c in tracks if id(c) not in used and sweep_gate_score(c)>freeze['threshold']),key=sweep_score,reverse=True)[:remaining]
     options=[]
     for c in tracks:
      if id(c) in used:continue
      branch,value=branch_score(c)
      if branch and value>cut[branch]:options.append((value/cut[branch],c))
     options.sort(key=lambda x:x[0],reverse=True);two=[x[1] for x in options[:remaining]]
     result={'baseline':base,'ungated':ungated,'gate500':gated,'two_branch':two};entry={'source':item['id'],'offset':off,'condition':cond,'shape':shape,'speed':speed,'direction':direction,'baseline_alert':basealert,'base_strict_hit':basehit,'modes':{}}
     for mode,cand in result.items():
      if mode=='baseline':entry['modes'][mode]={'alert':basealert,'strict_hit':basehit,'count':len(base)}
      else:entry['modes'][mode]={'alert':bool(basealert or cand),'strict_hit':bool(basehit or (truth and any(strict(c,truth) for c in cand))),'count':len(cand)}
     rows.append(entry)
  print('SITE_DONE',item['id'],flush=True)
 summary={}
 for speed in SPEEDS:
  for direction in DIRECTIONS:
   v=[x for x in rows if x['shape']=='chirp' and x['speed']==speed and x['direction']==direction];assert len(v)==63
   summary[f'{speed:.3f}_{direction:+d}']={'cases':len(v),**{m:sum(x['modes'][m]['strict_hit'] for x in v) for m in ('baseline','ungated','gate500','two_branch')}}
 bg=[x for x in rows if x['shape']=='background'];assert len(bg)==63
 background={'cases':len(bg),**{m:{'alert_cases':sum(x['modes'][m]['alert'] for x in bg),'additional_cases':sum(x['modes'][m]['alert'] and not x['baseline_alert'] for x in bg),'extra_track_cases':sum(x['modes'][m]['count']>0 for x in bg) if m!='baseline' else 0} for m in ('baseline','ungated','gate500','two_branch')}}
 note='Exploratory development: used sites previously inspected for slope gate; not independent. Per-branch max on 144 training backgrounds; normalized scores compete for remaining slots. Strict hit requires emitted spectral track same channel, >=50% true frames within 60 Hz and fitted slope same sign >=50% target slope; constant-frequency candidate does not count as strict sweep hit, but still consumes output slot. No production changes. 0.9s injected -25dB, 7 source recordings, correlated windows and conditions.'
 OUT.write_text(json.dumps({'note':note,'thresholds':cut,'summary':summary,'background':background,'rows':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('RESULT',json.dumps({'thresholds':cut,'summary':summary,'background':background}),flush=True)
if __name__=='__main__':main()
