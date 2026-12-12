"""Exploratory continuity re-ranking: train-background cutoff, paired comparisons."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr, isd_weak_stage1_diagnosis as diag, stereo_locator_adaptive as det
import stereo_spectral_track_all_candidates as alltracks
from evaluate_track_unified import unified_match
from diagnose_track_hits_and_background import get_case,score_track
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';TRAIN=ROOT/'experiments/datasets/isd_expansion';TEST=ROOT/'experiments/datasets/urban_world_track_test';OUT=ART/'track_continuity_experiment.json'

def continuity(c):
 t=np.asarray(c['times']);f=np.asarray(c['frequencies']);
 if len(t)<3:return 0.
 residual=float(np.median(np.abs(f-np.polyval(np.polyfit(t-t[0],f,1),t-t[0]))))
 # Reward trajectory linearity, not target slope or ground truth.
 return float(c['score']/(1.+residual/50.))

def extract(raw):
 wave,_=det.read_audio(raw);return alltracks.tracks(wave)

def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'track_unified_freeze.json').read_text(encoding='utf8'))
 for name,sha in freeze['hashes'].items():
  if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=sha:raise ValueError(name)
 train=json.loads((TRAIN/'manifest.json').read_text(encoding='utf8')); scores=[]
 for item in [x for x in train['files'] if x['split']=='train']:
  p=TRAIN/item['file']; digest=hashlib.sha256(p.read_bytes()).hexdigest(); assert digest==item['sha256']; audio=audio_from_file(p)
  for off in (0,9,18):
   clip=audio[off*tr.RATE:(off+8)*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
   for cond in tr.COND:
    _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);scores.append(max((continuity(x) for x in extract(bg)),default=0.))
  print('TRAIN',item['file'],flush=True)
 assert len(scores)==144; cut=max(scores);print('TRAIN_CUT',cut,flush=True)
 prior=json.loads((ART/'track_unified_results.json').read_text(encoding='utf8')); records=[x for x in prior['rows'] if x['split']=='independent' and x['shape'] in ('chirp','background')];items={x['id']:x for x in json.loads((TEST/'manifest.json').read_text(encoding='utf8'))['files']}; rows=[]
 for row in records:
  clip,digest,freq,start,ch=get_case(items[row['source']],row['offset']); raw,truth=diag.build_at_snr(clip,'chirp',row['condition'],freq,start,ch,-25.)
  if row['shape']=='background': _,raw,_=tr.build(clip,digest,row['offset'],'tone',row['condition'],freq,start,ch);truth=None
  tracks=extract(raw);ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);sc=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3]; old=[i for i in ids if sc[i]>tr.BASE_CUT]; slots=max(0,3-len(old));baseline=[x for x in tracks[:3] if x['score']>freeze['track_threshold']][:slots];oldhit=bool(truth and any(unified_match(pool[i],truth,'chirp',False) for i in old));basehit=bool(oldhit or (truth and any(unified_match(x,truth,'chirp',True) for x in baseline)));basealert=bool(old or baseline);assert (basehit==row['combined_hit'] if truth else basealert==row['combined_alert'])
  # Preserve all baseline track alerts; continuity scores only use unused track slots.
  used={id(x) for x in baseline}; extra=sorted((x for x in tracks if id(x) not in used and continuity(x)>cut),key=continuity,reverse=True)[:max(0,slots-len(baseline))];hits=[x for x in extra if truth and unified_match(x,truth,'chirp',True)];newhit=bool(basehit or hits);newalert=bool(basealert or extra)
  rows.append({'source':row['source'],'site':row['site'],'offset':row['offset'],'condition':row['condition'],'shape':row['shape'],'baseline_hit':basehit,'new_hit':newhit,'baseline_alert':basealert if not truth else None,'new_alert':newalert if not truth else None,'extra_count':len(extra),'extra_matches':[{'continuity_score':continuity(x),'original_score':x['score'],'coverage':score_track(x,truth)['coverage']} for x in hits]})
  print('TEST',len(rows),row['shape'],flush=True)
 chirps=[x for x in rows if x['shape']=='chirp']; bg=[x for x in rows if x['shape']=='background'];assert len(chirps)==72 and len(bg)==72
 gain=[x for x in chirps if x['new_hit'] and not x['baseline_hit']]; summary={'train_background_cases':len(scores),'continuity_cut':cut,'chirp_cases':len(chirps),'baseline_hits':sum(x['baseline_hit'] for x in chirps),'new_hits':sum(x['new_hit'] for x in chirps),'gained':len(gain),'gained_coverage_at_least_50pct':sum(any(v['coverage']>=.5 for v in x['extra_matches']) for x in gain),'background_cases':len(bg),'baseline_background_alert_cases':sum(x['baseline_alert'] for x in bg),'new_background_alert_cases':sum(x['new_alert'] for x in bg),'additional_background_alert_cases':sum(x['new_alert'] and not x['baseline_alert'] for x in bg),'background_cases_extra_track_even_if_already_alerted':sum(x['extra_count']>0 for x in bg)}
 OUT.write_text(json.dumps({'note':'Exploratory post-hoc reuse of previously inspected independent test, no longer untouched. Score=original score/(1+median absolute linear-fit residual Hz/50), trained background max threshold; old alert ordering preserved; up to 3. Match uses >=3 interpolated points within 60Hz, coverage descriptive. No production changes. Background has no exhaustive annotation.', 'summary':summary,'rows':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(summary),flush=True)
if __name__=='__main__':main()
