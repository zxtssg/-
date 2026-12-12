"""Replay only the 221 strict -25dB misses; fixed pipeline."""
from pathlib import Path
import sys,json,collections,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import diagnose_track_hits_and_background as helper
from evaluate_sweep_snr import generate
from evaluate_sweep_second_stage import setup,predict,CUT
from evaluate_sweep_two_branch import strict
from sweep_two_branch import branch_score
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_guard_holdout';OUT=ART/'weak221_stage_diagnosis.json'
def main():
 if OUT.exists():raise FileExistsError(OUT)
 prior=json.loads((ART/'sweep_guard_holdout_results.json').read_text(encoding='utf8'));model=json.loads((ART/'sweep_second_stage_comparison.json').read_text(encoding='utf8'));freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));items={x['id']:x for x in json.loads((DATA/'manifest.json').read_text(encoding='utf8'))['files']};helper.DATA=DATA
 misses=[r for r in prior['rows'] if r['shape']=='chirp' and r['target_snr']==-25 and not r['after_sweep_hit']];assert len(misses)==221;rows=[]
 for r in misses:
  clip,digest,freq,start,ch=helper.get_case(items[r['source']],r['offset']);raw,truth=generate(clip,r['condition'],freq,start,ch,r['speed'],r['direction'],-25.);tracks,base,candidates,alert,slots=setup(raw,freeze);matched=[c for c in tracks if strict(c,truth)];basehit=any(strict(c,truth) for c in base);eligible=[c for _,c in candidates if strict(c,truth)];passed=[c for c in eligible if predict(model['model'],c)>model['threshold_logit']]
  if not matched:cat='no_strict_track'
  elif not eligible and not basehit:cat='branch_score_cut'
  elif not passed and not basehit:cat='model_filter'
  else:cat='ranking_or_slots'
  rows.append({**{k:r[k] for k in ('source','offset','condition','speed','direction')},'category':cat,'matching_tracks':len(matched),'best_matches':[{'branch':branch_score(c)[0],'score':branch_score(c)[1],'cut_ratio':branch_score(c)[1]/CUT[branch_score(c)[0]] if branch_score(c)[0] else 0,'model_logit':predict(model['model'],c)} for c in matched]})
  if len(rows)%25==0:print('REPLAY',len(rows),flush=True)
 counts=dict(collections.Counter(r['category'] for r in rows));out={'note':'Post-hoc development diagnosis, strict match unchanged, source recording conditions correlated.','summary':counts,'rows':rows};OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(counts),flush=True)
if __name__=='__main__':main()
