"""Compare frozen old ranker to an exploratory ridge baseline, train/validation only."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr
import isd_weak_stage1_diagnosis as diag
import stereo_locator_adaptive as det
import stereo_spectral_track_baseline as ridge
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/isd_expansion';OUT=ART/'spectral_track_baseline_results.json'
if OUT.exists():raise FileExistsError(OUT)
mani=json.loads((DATA/'manifest.json').read_text(encoding='utf8')); allowed=[i for i in mani['files'] if i['split'] in ('train','validation')]
assert len([i for i in allowed if i['split']=='train'])==16 and len([i for i in allowed if i['split']=='validation'])==8
train_bg=[];rows=[]
for item in allowed:
 p=DATA/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p)
 for off in (0,9,18):
  clip=audio[off*tr.RATE:(off+8)*tr.RATE];assert len(clip)==8*tr.RATE
  rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
  for cond in tr.COND:
   _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);bg_audio,_=det.read_audio(bg);bg_tracks=ridge.tracks(bg_audio);bgmax=max((x['score'] for x in bg_tracks),default=0.)
   if item['split']=='train':train_bg.append(bgmax);continue
   for shape in ('chirp','background'):
    if shape=='chirp':raw,truth=diag.build_at_snr(clip,shape,cond,freq,start,ch,-25.);wave,_=det.read_audio(raw);ts=ridge.tracks(wave)
    else:raw=bg;truth=None;ts=bg_tracks
    lists=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48);sc=tr.ranker.scores(pool,tr.BASE);order=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];old_alert=[i for i in order if sc[i]>tr.BASE_CUT];labels=[] if truth is None else [tr.is_hit(c,truth,shape) for c in pool]
    rows.append({'source':Path(item['file']).stem,'group':item['location_group'],'offset':off,'condition':cond,'shape':shape,'old_pool_hit':bool(any(labels)),'old_hit':bool(any(labels[i] for i in old_alert)) if truth else False,'old_alert_count':len(old_alert),'track_scores':[x['score'] for x in ts],'track_labels':[ridge.is_chirp_hit(x,truth) for x in ts] if truth else [False]*len(ts)})
 print('SOURCE_DONE',item['split'],item['location_group'],Path(item['file']).name,flush=True)
assert len(train_bg)==144 and len(rows)==144
# Strict greater than the max training-background score yields zero training alerts.
cut=max(train_bg)
summary={}
for shape in ('chirp','background'):
 group=[r for r in rows if r['shape']==shape];s={'cases':len(group),'old_pool':0,'track_pool':0,'old_final':0,'track_final':0,'combined_final':0,'old_bg':0,'track_bg':0,'combined_bg':0,'combined_gained':0,'combined_lost':0}
 for r in group:
  ix=[i for i,x in enumerate(r['track_scores']) if x>cut];available=max(0,3-r['old_alert_count']);union_ix=ix[:available];t_hit=any(r['track_labels'][i] for i in ix);u_hit=r['old_hit'] or any(r['track_labels'][i] for i in union_ix)
  if shape=='chirp':
   s['old_pool']+=int(r['old_pool_hit']);s['track_pool']+=int(any(r['track_labels']));s['old_final']+=int(r['old_hit']);s['track_final']+=int(t_hit);s['combined_final']+=int(u_hit);s['combined_gained']+=int(u_hit and not r['old_hit']);s['combined_lost']+=int(r['old_hit'] and not u_hit)
  else:
   s['old_bg']+=int(r['old_alert_count']>0);s['track_bg']+=int(bool(ix));s['combined_bg']+=int(bool(r['old_alert_count'] or union_ix))
 summary[shape]=s
out={'note':'Development-only validation: parameters prespecified, threshold max training background; no test recording accessed. Baseline original and union at most 3 outputs; track matching requires 3 ridge points near chirp while old matching uses legacy candidate predicate; counts are correlated synthetic cases, not natural event accuracy.', 'threshold':cut,'train_background_cases':len(train_bg),'train_background_alerts':sum(x>cut for x in train_bg),'summary':summary,'rows':rows}
OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('TRACK_EXPERIMENT_OK',json.dumps(summary), 'TRACK_CUT',cut,flush=True)
