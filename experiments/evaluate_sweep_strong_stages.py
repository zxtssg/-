"""Fixed system: strong-SNR candidate vs output stage diagnostics."""
from pathlib import Path
import sys,json,hashlib,collections
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,diagnose_track_hits_and_background as helper
from evaluate_sweep_speeds import SPEEDS,DIRECTIONS
from evaluate_sweep_snr import generate
from evaluate_sweep_two_branch import strict
from evaluate_sweep_second_stage import setup,predict
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_sweep_holdout';OUT=ART/'sweep_strong_snr_stages.json';SNRS=(-10.,-5.,0.)
def categorize(candidate,eligible,passed,hit):
 if hit:return 'hit'
 if not candidate:return 'no_strict_track'
 if not eligible:return 'not_eligible'
 if not passed:return 'model_rejected'
 return 'rank_or_no_slot'
def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));prior=json.loads((ART/'sweep_second_stage_comparison.json').read_text(encoding='utf8'));manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));model=prior['model'];threshold=prior['threshold_logit'];helper.DATA=DATA
 for p,h in freeze['hashes'].items():assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h
 rows=[]
 for item in manifest['files']:
  for off in (0,9,18):
   clip,digest,freq,start,ch=helper.get_case(item,off)
   for cond in tr.COND:
    for speed in SPEEDS:
     for direction in DIRECTIONS:
      for snr in SNRS:
       raw,truth=generate(clip,cond,freq,start,ch,speed,direction,snr);tracks,base,candidates,_,slots=setup(raw,freeze);selected=[c for _,c in candidates if predict(model,c)>threshold][:slots];basehit=any(strict(c,truth) for c in base);candidate=any(strict(c,truth) for c in tracks);eligible=bool(basehit or any(strict(c,truth) for _,c in candidates));passed=bool(basehit or any(strict(c,truth) and predict(model,c)>threshold for _,c in candidates));hit=bool(basehit or any(strict(c,truth) for c in selected));assert not hit or candidate;assert not eligible or candidate;assert not passed or eligible;assert not hit or passed
       rows.append({'source':item['id'],'offset':off,'condition':cond,'speed':speed,'direction':direction,'target_snr':snr,'measured_snr':truth['snr_db'],'candidate':candidate,'eligible':eligible,'passed':passed,'hit':hit,'slots':slots,'category':categorize(candidate,eligible,passed,hit)})
  print('SITE_DONE',item['id'],flush=True)
 summary={}
 for snr in SNRS:
  v=[x for x in rows if x['target_snr']==snr];assert len(v)==504;per={}
  for speed in SPEEDS:
   w=[x for x in v if x['speed']==speed];assert len(w)==126;per[f'{speed:.3f}']={'cases':len(w),'candidate':sum(x['candidate'] for x in w),'hit':sum(x['hit'] for x in w),'categories':dict(collections.Counter(x['category'] for x in w))}
  summary[str(snr)]={'cases':len(v),'candidate':sum(x['candidate'] for x in v),'eligible':sum(x['eligible'] for x in v),'passed':sum(x['passed'] for x in v),'hit':sum(x['hit'] for x in v),'categories':dict(collections.Counter(x['category'] for x in v)),'by_speed':per}
 result={'note':'Development recordings previously inspected; correlated cases, not independent test. All same-channel tracks from current peak connected-component extractor considered at candidate stage, before branch thresholds/top3. Eligible includes baseline track or branch passing cutoff; passed adds learned classifier but not alert slot limit. Strict match: >=50% target frames within 60 Hz with correct direction and >=50% true slope. Original constant-frequency candidates can use slots but do not count as strict sweep detection. Baseline preserved; max3. -10,-5,0 dB synthetic 0.9s. Background copied from prior same data once.','prior_model_sha256':hashlib.sha256((ART/'sweep_second_stage_comparison.json').read_bytes()).hexdigest(),'summary':summary,'background':prior['background'],'rows':rows};OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(summary),'BACKGROUND',json.dumps(prior['background']),flush=True)
if __name__=='__main__':main()
