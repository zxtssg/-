"""Frozen sweep channel evaluation on preselected new Urban World sites."""
from pathlib import Path
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,isd_weak_stage1_diagnosis as diag, stereo_locator_adaptive as det
import diagnose_track_hits_and_background as helper
from evaluate_track_unified import unified_match
from evaluate_sweep_channel import sweep_score,extract
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_sweep_holdout';OUT=ART/'sweep_independent_results.json'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));sel=json.loads((ART/'sweep_independent_selection.json').read_text(encoding='utf8'));manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'))
 for p,h in freeze['hashes'].items():assert sha(ROOT/p)==h
 assert manifest['selection_sha256']==sha(ART/'sweep_independent_selection.json') and sel['freeze_sha256']==sha(ART/'sweep_independent_freeze.json')
 assert [x['id'] for x in manifest['files']]==[x['id'] for x in sel['files']];helper.DATA=DATA;rows=[]
 for item in manifest['files']:
  assert sha(DATA/item['file'])==item['sha256']
  for off in (0,9,18):
   clip,digest,freq,start,ch=helper.get_case(item,off)
   for cond in tr.COND:
    for shape in ('tone','pulse_train','chirp','background'):
     if shape=='background':_,raw,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);truth=None
     else:raw,truth=diag.build_at_snr(clip,shape,cond,freq,start,ch,-25.)
     tracks=extract(raw);ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];old=[i for i in ids if scores[i]>tr.BASE_CUT];slots=max(0,3-len(old));base=[x for x in tracks[:3] if x['score']>freeze['old_track_threshold']][:slots];used={id(x) for x in base};extra=sorted((x for x in tracks if id(x) not in used and sweep_score(x)>freeze['threshold']),key=sweep_score,reverse=True)[:max(0,slots-len(base))]
     bh=bool(truth and (any(unified_match(pool[i],truth,shape,False) for i in old) or any(unified_match(x,truth,shape,True) for x in base)));nh=bool(bh or (truth and any(unified_match(x,truth,shape,True) for x in extra)));ba=bool(old or base);na=bool(ba or extra)
     rows.append({'source':item['id'],'city':item['city'],'site':item['location'],'offset':off,'condition':cond,'shape':shape,'baseline_hit':bh,'new_hit':nh,'baseline_alert':ba if not truth else None,'new_alert':na if not truth else None,'extra_count':len(extra),'extra_matching_coverage':[helper.score_track(x,truth)['coverage'] for x in extra if shape=='chirp' and unified_match(x,truth,shape,True)]})
  print('SITE_DONE',item['id'],item['city'],flush=True)
 def summ(rs):
  out={}
  for shape in ('tone','pulse_train','chirp','background'):
   v=[x for x in rs if x['shape']==shape]
   if shape=='background':out[shape]={'cases':len(v),'baseline_alert_cases':sum(x['baseline_alert'] for x in v),'new_alert_cases':sum(x['new_alert'] for x in v),'additional_alert_cases':sum(x['new_alert'] and not x['baseline_alert'] for x in v),'cases_extra_track':sum(x['extra_count']>0 for x in v)}
   else:
    gain=[x for x in v if x['new_hit'] and not x['baseline_hit']];out[shape]={'cases':len(v),'baseline_hits':sum(x['baseline_hit'] for x in v),'new_hits':sum(x['new_hit'] for x in v),'gained':len(gain),'gain_coverage_50pct':sum(any(c>=.5 for c in x['extra_matching_coverage']) for x in gain) if shape=='chirp' else None}
  return out
 result={'note':'Frozen score and threshold before metadata selection/download. New locations and files but same dataset/cities and recording setup. Synthetic injections -25 dB, correlated windows/conditions; permissive >=3-point time-frequency matching; background lacks exhaustive annotations. Baseline alerts preserved, max3.','freeze_sha256':sha(ART/'sweep_independent_freeze.json'),'manifest_sha256':sha(DATA/'manifest.json'),'summary':summ(rows),'sites':{x['id']:summ([r for r in rows if r['source']==x['id']]) for x in manifest['files']},'rows':rows}
 OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(result['summary']),flush=True)
if __name__=='__main__':main()
