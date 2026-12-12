"""Uniform time-frequency evaluation for fixed old and spectral-track detectors."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr
import isd_weak_stage1_diagnosis as diag
import stereo_locator_adaptive as det
import stereo_spectral_track_baseline as ridge
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';OUT=ART/'track_unified_results.json'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def unified_match(c,truth,shape,is_track):
 """Same 256-sample time grid, same channel and 3 points within 60 Hz."""
 if c['channel']!=truth['channel']:return False
 begin=max(c['start'],truth['start']);end=min(c['end'],truth['end'])
 if end<begin:return False
 t0=ridge.NFFT/(2*tr.RATE);hop=ridge.HOP/tr.RATE
 a=max(0,int(np.ceil((begin-t0)/hop-1e-8)));b=int(np.floor((end-t0)/hop+1e-8));t=t0+np.arange(a,b+1)*hop
 if len(t)<3:return False
 f=np.interp(t,c['times'],c['frequencies']) if is_track else np.full(len(t),c['frequency_hz'])
 expected=(truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(t-truth['start'])/(truth['end']-truth['start'])) if shape=='chirp' else np.full(len(t),truth['frequency_hz'])
 return bool(np.count_nonzero(np.abs(f-expected)<=60)>=3)
def main():
 freeze=json.loads((ART/'track_unified_freeze.json').read_text(encoding='utf8'))
 for path,digest in freeze['hashes'].items():
  if sha(ROOT/path)!=digest:raise ValueError('frozen input changed: '+path)
 if OUT.exists():raise FileExistsError(OUT)
 old=json.loads((ROOT/'experiments/datasets/isd_expansion/manifest.json').read_text(encoding='utf8'))
 validation=[{'root':str(ROOT/'experiments/datasets/isd_expansion'),'file':x['file'],'sha256':x['sha256'],'site':x['location_group'],'source':Path(x['file']).stem,'split':'validation'} for x in old['files'] if x['split']=='validation']
 manifest=json.loads((ROOT/'experiments/datasets/urban_world_track_test/manifest.json').read_text(encoding='utf8'))
 independent=[{'root':str(ROOT/'experiments/datasets/urban_world_track_test'),'file':x['file'],'sha256':x['sha256'],'site':x['city']+' / '+x['location'],'source':x['id'],'split':'independent'} for x in manifest['files']]
 assert len(validation)==8 and len(independent)==len(freeze['independent_ids']) and [x['source'] for x in independent]==freeze['independent_ids']
 threshold=freeze['track_threshold'];rows=[];snrs=[];excluded=[]
 for item in validation+independent:
  p=Path(item['root'])/item['file'];digest=sha(p);assert digest==item['sha256'];audio=audio_from_file(p)
  for off in (0,9,18):
   clip=audio[off*tr.RATE:(off+8)*tr.RATE]
   if len(clip)!=8*tr.RATE:excluded.append({'source':item['source'],'offset':off});continue
   rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
   for cond in tr.COND:
    _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch)
    for shape in ('tone','pulse_train','chirp','background'):
     if shape=='background':raw=bg;truth=None
     else:raw,truth=diag.build_at_snr(clip,shape,cond,freq,start,ch,-25.);snrs.append(truth['snr_db'])
     wave,_=det.read_audio(raw);tracks=ridge.tracks(wave);lists=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE)
     order=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];ia=[i for i in order if scores[i]>tr.BASE_CUT];it=[i for i,t in enumerate(tracks) if t['score']>threshold];iu=it[:max(0,3-len(ia))]
     a=[unified_match(c,truth,shape,False) for c in pool] if truth else [False]*len(pool);b=[unified_match(c,truth,shape,True) for c in tracks] if truth else [False]*len(tracks)
     ah=any(a[i] for i in ia);bh=any(b[i] for i in it);uh=ah or any(b[i] for i in iu)
     rows.append({'split':item['split'],'source':item['source'],'site':item['site'],'offset':off,'condition':cond,'shape':shape,'old_pool':any(a),'track_pool':any(b),'old_hit':ah,'track_hit':bh,'combined_hit':uh,'old_alert':bool(ia) if not truth else False,'track_alert':bool(it) if not truth else False,'combined_alert':bool(ia or iu) if not truth else False})
  print('SOURCE_DONE',item['split'],item['source'],flush=True)
 def summarize(q):
  return {'cases':len(q),'old_pool':sum(x['old_pool'] for x in q),'track_pool':sum(x['track_pool'] for x in q),'old_hit':sum(x['old_hit'] for x in q),'track_hit':sum(x['track_hit'] for x in q),'combined_hit':sum(x['combined_hit'] for x in q),'gained':sum(x['combined_hit'] and not x['old_hit'] for x in q),'lost':sum(x['old_hit'] and not x['combined_hit'] for x in q),'old_background_alert':sum(x['old_alert'] for x in q),'track_background_alert':sum(x['track_alert'] for x in q),'combined_background_alert':sum(x['combined_alert'] for x in q),'new_background_alert':sum(x['combined_alert'] and not x['old_alert'] for x in q)}
 summary={split:{sh:summarize([x for x in rows if x['split']==split and x['shape']==sh]) for sh in ('tone','pulse_train','chirp','background')} for split in ('validation','independent')}
 sites={site:{sh:summarize([x for x in rows if x['split']=='independent' and x['site']==site and x['shape']==sh]) for sh in ('tone','pulse_train','chirp','background')} for site in sorted({x['site'] for x in rows if x['split']=='independent'})}
 result={'note':'Independent source cities and dataset previously represented in development; new locations and files, not unseen-city/device. Artificial weak targets; correlated cases; uniform predicate can make chance coincidences, not proof of true discovery. Background lacks exhaustive real annotations.','thresholds':{'old':tr.BASE_CUT,'track':threshold},'freeze_sha256':sha(ART/'track_unified_freeze.json'),'source_counts':{'validation':len(validation),'independent':len(independent)},'snr_min':min(snrs),'snr_max':max(snrs),'excluded':excluded,'summary':summary,'independent_sites':sites,'rows':rows}
 OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('UNIFIED_EXPERIMENT_OK',len(rows),json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
