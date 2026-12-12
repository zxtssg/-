"""Paired alternative alert-slot allocation, fixed detector and model."""
from pathlib import Path
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,isd_weak_stage1_diagnosis as diag,stereo_locator_adaptive as det,diagnose_track_hits_and_background as helper
from evaluate_sweep_speeds import SPEEDS,DIRECTIONS,coverage
from evaluate_sweep_snr import generate
from evaluate_sweep_two_branch import strict
from evaluate_sweep_second_stage import predict,CUT
from evaluate_sweep_channel import extract
from sweep_two_branch import branch_score
from evaluate_track_unified import unified_match
from sweep_guard_allocation import allocate_guard
import sweep_path_accumulator as accumulator
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_guard_holdout';OUT=ART/'weak_path_accumulator_development.json';SNRS=(-25.,)

def allocate(existing,candidates,limit=3):
 """Reserve final slot only when full and eligible new track exists; no duplicates."""
 existing=existing[:limit]
 original=existing+([('sweep',c) for c in candidates[:max(0,limit-len(existing))]])
 if len(existing)==limit and candidates:return original,existing[:limit-1]+[('sweep',candidates[0])],True
 return original,original,False

def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));prior=json.loads((ART/'sweep_second_stage_comparison.json').read_text(encoding='utf8'));manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));guard=json.loads((ART/'sweep_guard_holdout_freeze.json').read_text(encoding='utf8'));selection=json.loads((ART/'sweep_guard_holdout_selection.json').read_text(encoding='utf8'));model=prior['model'];threshold=prior['threshold_logit'];helper.DATA=DATA
 assert manifest['selection_sha256']==hashlib.sha256((ART/'sweep_guard_holdout_selection.json').read_bytes()).hexdigest()
 assert selection['freeze_sha256']==hashlib.sha256((ART/'sweep_guard_holdout_freeze.json').read_bytes()).hexdigest()
 assert [x['id'] for x in manifest['files']]==[x['id'] for x in selection['files']]
 for p,h in guard['hashes'].items():assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h
 for p,h in freeze['hashes'].items():assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h
 calibration=json.loads((ART/'weak_path_accumulator_calibration.json').read_text(encoding='utf8'))
 assert hashlib.sha256((ROOT/'experiments/sweep_path_accumulator.py').read_bytes()).hexdigest()==calibration['accumulator_sha256']
 rows=[]
 for item in manifest['files']:
  for off in (0,9,18):
   clip,digest,freq,start,ch=helper.get_case(item,off)
   for cond in tr.COND:
    cases=[('background',None,None,None)]+[(sh,None,None,diag.build_at_snr(clip,sh,cond,freq,start,ch,-25.)) for sh in ('tone','pulse_train')]+[('chirp',speed,direction,generate(clip,cond,freq,start,ch,speed,direction,snr)) for speed in SPEEDS for direction in DIRECTIONS for snr in SNRS]
    for shape,speed,direction,payload in cases:
     if shape=='background':_,raw,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);truth=None;snr=None
     else:raw,truth=payload;snr=round(truth['snr_db'])
     tracks=extract(raw);ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);ix=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];old=[pool[i] for i in ix if scores[i]>tr.BASE_CUT];oldslots=max(0,3-len(old));base=[c for c in tracks[:3] if c['score']>freeze['old_track_threshold']][:oldslots];used={id(c) for c in base};existing=[('old',c) for c in old]+[('track',c) for c in base];can=[]
     for c in tracks:
      if id(c) in used:continue
      branch,val=branch_score(c)
      if branch and val>CUT[branch] and predict(model,c)>threshold:can.append((val/CUT[branch],c))
     candidates=[c for _,c in sorted(can,key=lambda x:x[0],reverse=True)];_,before,_=allocate_guard(existing,candidates);wave,_=det.read_audio(raw);new=[c for c in accumulator.tracks(wave) if c['score']>calibration['threshold']][:max(0,3-len(before))];after=before+[('accumulator',c) for c in new];swapped=False
     def strict_hit(entries):return bool(truth and shape=='chirp' and any(kind!='old' and strict(c,truth) for kind,c in entries))
     def general_hit(entries):
      if not truth:return False
      if shape=='chirp':return any((coverage(c,truth,False)[0]>=3 if kind=='old' else coverage(c,truth,True)[0]>=3) for kind,c in entries)
      return any(unified_match(c,truth,shape,kind!='old') for kind,c in entries)
     b_hit=strict_hit(before);a_hit=strict_hit(after);b_general=general_hit(before);a_general=general_hit(after)
     rows.append({'source':item['id'],'offset':off,'condition':cond,'shape':shape,'target_snr':snr,'speed':speed,'direction':direction,'before_sweep_hit':b_hit,'after_sweep_hit':a_hit,'before_general_hit':b_general,'after_general_hit':a_general,'before_alerts':len(before),'after_alerts':len(after),'replaced':swapped,'replaced_type':existing[-1][0] if swapped else None})
  print('SITE_DONE',item['id'],flush=True)
 def aggregate(v):
  return {'cases':len(v),'strict_before':sum(x['before_sweep_hit'] for x in v),'strict_after':sum(x['after_sweep_hit'] for x in v),'strict_gained':sum(x['after_sweep_hit'] and not x['before_sweep_hit'] for x in v),'strict_lost':sum(x['before_sweep_hit'] and not x['after_sweep_hit'] for x in v),'general_before':sum(x['before_general_hit'] for x in v),'general_after':sum(x['after_general_hit'] for x in v),'general_lost':sum(x['before_general_hit'] and not x['after_general_hit'] for x in v),'general_gained':sum(x['after_general_hit'] and not x['before_general_hit'] for x in v),'cases_replaced':sum(x['replaced'] for x in v),'alert_cases_before':sum(x['before_alerts']>0 for x in v),'alert_cases_after':sum(x['after_alerts']>0 for x in v),'alerts_before':sum(x['before_alerts'] for x in v),'alerts_after':sum(x['after_alerts'] for x in v)}
 summary={'background':aggregate([x for x in rows if x['shape']=='background']),'tone':aggregate([x for x in rows if x['shape']=='tone']),'pulse_train':aggregate([x for x in rows if x['shape']=='pulse_train'])}
 for snr in SNRS:
  v=[x for x in rows if x['shape']=='chirp' and x['target_snr']==snr];assert len(v)==len(manifest['files'])*72;summary[str(snr)]=aggregate(v);summary[str(snr)]['by_speed']={str(round(speed,3)):aggregate([x for x in v if x['speed']==speed]) for speed in SPEEDS}
 out={'guard_freeze_sha256':hashlib.sha256((ART/'sweep_guard_holdout_freeze.json').read_bytes()).hexdigest(),'manifest_sha256':hashlib.sha256((DATA/'manifest.json').read_bytes()).hexdigest(),'note':'Development-only reused recordings. Accumulate whitened time-frequency path energy across 55 frames with fixed bank of positive/negative slopes. Max training background threshold; new candidates only fill free slots; existing guarded output never replaced. Path times/frequencies are template predictions, not individually observed peaks. Scores are not compared cross-system. Strict sweep hit requires matching trajectory coverage >=50% and slope; general hit uses permissive >=3 points; replaced does not prove a real clue was lost. Tone/pulse tested -25 dB, other sounds not tested. Same 7 recordings and correlated windows/conditions. Background not exhaustively annotated.', 'model_sha256':hashlib.sha256((ART/'sweep_second_stage_comparison.json').read_bytes()).hexdigest(),'summary':summary,'rows':rows};OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(summary),flush=True)
if __name__=='__main__':main()
