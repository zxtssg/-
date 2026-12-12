from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_stage1_diagnosis as d
import isd_weak_train_validation as tr
import stereo_locator_adaptive as old
import isd_candidate_relaxed_experiment as relaxed
from generate_ihta_low_alert_cases import audio_from_file
DATA=ROOT/'experiments/datasets/isd_expansion';OUT=ROOT/'experiments/adaptive_study/isd_candidate_relaxed_diagnosis.json';SHAPES=tr.SHAPES;CONDS=tr.COND;TH=tr.BASE_CUT

def evaluate(detector,raw,truth,shape):
 lists=detector.candidate_lists(raw,profile='sensitive',limit=24);pool=detector.pool(lists['original'],lists['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);labels=[tr.is_hit(c,truth,shape) for c in pool];hits=[i for i,x in enumerate(labels) if x];order=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True);rank=min((order.index(i)+1 for i in hits),default=None);best=max((scores[i] for i in hits),default=None);top3=any(labels[i] for i in order[:3]);final=any(labels[i] and scores[i]>TH for i in order[:3]);
 return {'pool_hit':bool(hits),'candidate_count':len(pool),'original_count':len(lists['original']),'adjusted_count':len(lists['adjusted']),'hit_count':len(hits),'best_hit_rank':rank,'best_hit_score':None if best is None else float(best),'top3_hit':top3,'final_hit':final,'best_hit_candidate':None if not hits else pool[max(hits,key=lambda i:scores[i])]}
mani=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));items=[x for x in mani['files'] if x['split']=='validation'];assert len(items)==8
rows=[]
for item in items:
 p=DATA/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p)
 for offset in (0,9,18):
  clip=audio[offset*tr.RATE:(offset+8)*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{offset}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
  for cond in CONDS:
   for shape in SHAPES:
    raw,truth=d.build_at_snr(clip,shape,cond,freq,start,ch,-25.0);a=evaluate(old,raw,truth,shape);b=evaluate(relaxed,raw,truth,shape)
    rows.append({'source':Path(item['file']).stem,'city':item['city'],'group':item['location_group'],'offset':offset,'condition':cond,'shape':shape,'old':a,'relaxed':b})
 print('DIAG',Path(item['file']).stem,flush=True)
summary={}
for shape in SHAPES:
 q=[x for x in rows if x['shape']==shape];summary[shape]={}
 for name in ('old','relaxed'):
  s=[x[name] for x in q];rank=[x['best_hit_rank'] for x in s if x['best_hit_rank'] is not None];score=[x['best_hit_score'] for x in s if x['best_hit_score'] is not None]
  summary[shape][name]={'cases':len(q),'pool_hits':sum(x['pool_hit'] for x in s),'ranked_top3_hits':sum(x['top3_hit'] for x in s),'final_hits':sum(x['final_hit'] for x in s),'pool_misses':sum(not x['pool_hit'] for x in s),'mean_best_hit_rank_when_present':None if not rank else float(np.mean(rank)),'median_best_hit_score_when_present':None if not score else float(np.median(score)),'hit_case_saturated_per_variant':sum(x['original_count']==24 or x['adjusted_count']==24 for x in s)}
 paired={'old_only_pool':sum(x['old']['pool_hit'] and not x['relaxed']['pool_hit'] for x in q),'relaxed_only_pool':sum(not x['old']['pool_hit'] and x['relaxed']['pool_hit'] for x in q),'both_pool_no_final':sum(x['old']['pool_hit'] and x['relaxed']['pool_hit'] and not x['relaxed']['final_hit'] for x in q)}
 summary[shape]['paired']=paired
report={'note':'Validation-only post-hoc diagnosis at -25 dB; 8 recordings/2 site groups, 72 correlated cases per shape; fixed old ranker and baseline threshold; holdout untouched. Candidate detector compared: current sensitive vs relaxed support gate copy.','target_snr_db':-25,'opened_validation_recordings':8,'case_count':len(rows),'threshold':TH,'summary':summary,'rows':rows}
OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('DIAG_OK',len(rows),'cases',flush=True)
for sh in SHAPES:print('DIAG_SUMMARY',sh,json.dumps(summary[sh],ensure_ascii=False),flush=True)
