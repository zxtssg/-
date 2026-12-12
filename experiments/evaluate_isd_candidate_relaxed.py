from pathlib import Path
import sys, json, hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_stage1_diagnosis as d
import isd_weak_train_validation as tr
import stereo_locator_adaptive as old
import isd_candidate_relaxed_experiment as new
from generate_ihta_low_alert_cases import audio_from_file
D=ROOT/'experiments/datasets/isd_expansion'; A=ROOT/'experiments/adaptive_study';out=A/'isd_candidate_relaxed_results.json'
if out.exists():raise FileExistsError(out)
m=json.loads((D/'manifest.json').read_text(encoding='utf8')); items=[i for i in m['files'] if i['split']=='validation'];assert len(items)==8
rows=[]
for item in items:
 p=D/item['file'];h=hashlib.sha256(p.read_bytes()).hexdigest();assert h==item['sha256'];audio=audio_from_file(p)
 for off in (0,9,18):
  x=audio[off*tr.RATE:(off+8)*tr.RATE];assert len(x)==8*tr.RATE
  rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{h}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
  for cond in tr.COND:
   for shape in tr.SHAPES:
    raw,t=d.build_at_snr(x,shape,cond,freq,start,ch,-25.0);results={}
    for name,det in [('old',old),('relaxed',new)]:
     l=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(l['original'],l['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);ix=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];labs=[tr.is_hit(c,t,shape) for c in pool];results[name]={'pool':any(labs),'final':any(labs[i] and scores[i]>tr.BASE_CUT for i in ix),'count':len(pool)}
    rows.append({'source':h,'offset':off,'condition':cond,'shape':shape,'result':results})
   _,bg,_=tr.build(x,h,off,'tone',cond,freq,start,ch);results={}
   for name,det in [('old',old),('relaxed',new)]:
    l=det.candidate_lists(bg,profile='sensitive',limit=24);pool=det.pool(l['original'],l['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);results[name]={'alert':any(s>tr.BASE_CUT for s in scores),'count':len(pool)}
   rows.append({'source':h,'offset':off,'condition':cond,'shape':'background','result':results})
 print('DONE',item['file'],flush=True)
summary={}
for shape in (*tr.SHAPES,'background'):
 q=[r for r in rows if r['shape']==shape];summary[shape]={'cases':len(q)}
 for name in ('old','relaxed'):
  summary[shape][name]={'pool_hits':sum(r['result'][name].get('pool',False) for r in q),'final_hits':sum(r['result'][name].get('final',False) for r in q),'background_alerts':sum(r['result'][name].get('alert',False) for r in q),'mean_candidates':float(np.mean([r['result'][name]['count'] for r in q]))}
result={'note':'Exploratory development comparison on 8 validation recordings; no test audio; 3 conditions per window correlated; fixed baseline threshold and model; no retraining. Candidate sensitivity relaxed support 3/5 to 2/5 and minimum 3 frames to 2. Not a fresh evaluation.','summary':summary,'rows':rows}
out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('RESULT',json.dumps(summary),flush=True)
