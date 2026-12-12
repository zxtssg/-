from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_stage1_diagnosis as d
import isd_weak_train_validation as tr
import stereo_locator_adaptive as old
import isd_candidate_capacity_experiment as cap48
from generate_ihta_low_alert_cases import audio_from_file
DATA=ROOT/'experiments/datasets/isd_expansion';OUT=ROOT/'experiments/adaptive_study/isd_candidate_capacity_results.json';SHAPES=tr.SHAPES;CONDS=tr.COND;TH=tr.BASE_CUT

def evaluate(detector,raw,truth=None,shape='background',limit=24):
 lists=detector.candidate_lists(raw,profile='sensitive',limit=limit);pool=detector.pool(lists['original'],lists['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);labels=[] if truth is None else [tr.is_hit(c,truth,shape) for c in pool];hit=[i for i,x in enumerate(labels) if x];order=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True);best_rank=min((order.index(i)+1 for i in hit),default=None);best_score=max((float(scores[i]) for i in hit),default=None);top=any(labels[i] for i in order[:3]) if truth is not None else False;final=any(labels[i] and scores[i]>TH for i in order[:3]) if truth is not None else False;
 return {'pool_hit':bool(hit),'candidate_count':len(pool),'original_count':len(lists['original']),'adjusted_count':len(lists['adjusted']),'hit_count':len(hit),'best_hit_rank':best_rank,'best_hit_score':best_score,'top3_hit':bool(top),'final_hit':bool(final),'background_alert':bool(any(scores[i]>TH for i in order[:3])) if truth is None else False}
mani=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));items=[x for x in mani['files'] if x['split']=='validation'];assert len(items)==8;rows=[]
for item in items:
 p=DATA/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p)
 for off in (0,9,18):
  clip=audio[off*tr.RATE:(off+8)*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
  for cond in CONDS:
   for shape in SHAPES:
    raw,truth=d.build_at_snr(clip,shape,cond,freq,start,ch,-25.0);a=evaluate(old,raw,truth,shape,24);b=evaluate(cap48,raw,truth,shape,48);rows.append({'source':Path(item['file']).stem,'group':item['location_group'],'offset':off,'condition':cond,'shape':shape,'limit24':a,'limit48':b})
   _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);a=evaluate(old,bg,None,'background',24);b=evaluate(cap48,bg,None,'background',48);rows.append({'source':Path(item['file']).stem,'group':item['location_group'],'offset':off,'condition':cond,'shape':'background','limit24':a,'limit48':b})
 print('DONE',Path(item['file']).stem,flush=True)
summary={}
for shape in (*SHAPES,'background'):
 q=[x for x in rows if x['shape']==shape];summary[shape]={'cases':len(q)}
 for name in ('limit24','limit48'):
  a=[x[name] for x in q];scores=[x['best_hit_score'] for x in a if x['best_hit_score'] is not None];ranks=[x['best_hit_rank'] for x in a if x['best_hit_rank'] is not None]
  cap=24 if name=='limit24' else 48
  summary[shape][name]={'pool_hits':sum(x['pool_hit'] for x in a),'top3_hits':sum(x['top3_hit'] for x in a),'final_hits':sum(x['final_hit'] for x in a),'background_alerts':sum(x['background_alert'] for x in a),'mean_candidates':float(np.mean([x['candidate_count'] for x in a])),'mean_best_hit_rank':None if not ranks else float(np.mean(ranks)),'median_best_hit_score':None if not scores else float(np.median(scores)),'list_saturation':sum(x['original_count']==cap or x['adjusted_count']==cap for x in a)}
 summary[shape]['paired']={'old_only_pool':sum(x['limit24']['pool_hit'] and not x['limit48']['pool_hit'] for x in q),'limit48_only_pool':sum(not x['limit24']['pool_hit'] and x['limit48']['pool_hit'] for x in q)}
report={'note':'Validation-only cap ablation at -25 dB. Detector criteria unchanged; per-channel output limit 24 vs 48, total candidate pool cap fixed at 48, baseline ranker and threshold fixed. 8 recordings/2 site groups, correlated cases; holdout not opened.','recordings':8,'case_count':len(rows),'per_channel_limit_comparison':[24,48],'pool_cap':48,'baseline_threshold':TH,'summary':summary,'rows':rows}
OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('CAPACITY_OK',len(rows),'cases',flush=True)
for shape in SHAPES:print('CAPACITY_SUMMARY',shape,json.dumps(summary[shape],ensure_ascii=False),flush=True)
print('CAPACITY_SUMMARY background',json.dumps(summary['background'],ensure_ascii=False),flush=True)
