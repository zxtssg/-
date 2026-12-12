"""Cache above-threshold sweep features on used development sites; no tuning."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,isd_weak_stage1_diagnosis as diag,stereo_locator_adaptive as det
import diagnose_track_hits_and_background as helper
from evaluate_track_unified import unified_match
from evaluate_sweep_channel import sweep_score,extract
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_sweep_holdout';OUT=ART/'sweep_background_feature_cache.json'
if OUT.exists():raise FileExistsError(OUT)
prev=json.loads((ART/'sweep_independent_results.json').read_text(encoding='utf8'));manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));items={x['id']:x for x in manifest['files']};freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));helper.DATA=DATA;rows=[]
for r in prev['rows']:
 if r['shape'] not in ('chirp','background'):continue
 item=items[r['source']];clip,digest,freq,start,ch=helper.get_case(item,r['offset'])
 if r['shape']=='background':_,raw,_=tr.build(clip,digest,r['offset'],'tone',r['condition'],freq,start,ch);truth=None
 else:raw,truth=diag.build_at_snr(clip,'chirp',r['condition'],freq,start,ch,-25.)
 tracks=extract(raw);ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);sc=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];old=[i for i in ids if sc[i]>tr.BASE_CUT];slots=max(0,3-len(old));base=[x for x in tracks[:3] if x['score']>freeze['old_track_threshold']][:slots];used={id(x) for x in base};can=[]
 for c in sorted((x for x in tracks if id(x) not in used and sweep_score(x)>freeze['threshold']),key=sweep_score,reverse=True):
  t=np.array(c['times']);f=np.array(c['frequencies']);slope,intercept=np.polyfit(t-t[0],f,1);step=np.diff(f);movement=float(abs(step).sum());res=float(np.median(abs(f-(slope*(t-t[0])+intercept))))
  can.append({'score':sweep_score(c),'slope':float(slope),'direction':abs(float(f[-1]-f[0]))/movement if movement else 0,'residual':res,'duration':float(t[-1]-t[0]+256/22050),'bandwidth':float(np.ptp(f)),'prominence':c['mean_prominence_db'],'channel_difference':c['mean_channel_difference'],'hit':bool(truth and unified_match(c,truth,'chirp',True)),'coverage':helper.score_track(c,truth)['coverage'] if truth else None})
 rows.append({'source':r['source'],'offset':r['offset'],'condition':r['condition'],'shape':r['shape'],'baseline_hit':r['baseline_hit'],'baseline_alert':r['baseline_alert'],'available':max(0,slots-len(base)),'candidates':can})
 print('DONE',len(rows),flush=True)
OUT.write_text(json.dumps({'note':'Post-hoc feature cache on already inspected test sites; not a fresh independent test.','rows':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('CACHE_OK',len(rows),flush=True)
