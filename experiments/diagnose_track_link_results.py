"""Inspect why validated gaps did/did not link; frozen validation only."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr, isd_weak_stage1_diagnosis as d
import stereo_spectral_track_all_candidates as det_tracks, stereo_track_optimization_experiment as opt
import stereo_locator_adaptive as det
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/isd_expansion';OUT=ART/'track_link_diagnostic.json'
if OUT.exists():raise FileExistsError(OUT)
freeze=json.loads((ART/'track_optimization_freeze.json').read_text(encoding='utf8'))
for p,h in freeze['hashes'].items():
 if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h:raise ValueError('frozen input changed '+p)
cut=20.14007461712275;manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));rows=[]
for item in [x for x in manifest['files'] if x['split']=='validation']:
 digest=hashlib.sha256((DATA/item['file']).read_bytes()).hexdigest();audio=audio_from_file(DATA/item['file'])
 for off in (0,9,18):
  clip=audio[off*tr.RATE:(off+8)*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
  for cond in tr.COND:
   _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch)
   for shape in ('chirp','background'):
    if shape=='chirp':raw,truth=d.build_at_snr(clip,shape,cond,freq,start,ch,-25.)
    else:raw=bg;truth=None
    wave,_=det.read_audio(raw);orig=det_tracks.tracks(wave);linked=opt.link_fragments(orig);merged=[x for x in linked[len(orig):] if x.get('parts',1)>1];base=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(base['original'],base['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];old_alert=sum(scores[i]>tr.BASE_CUT for i in ids);slots=max(0,3-old_alert)
    info=[]
    for x in merged:
     hit=bool(truth and opt.actual_match(x,truth,shape));score=x['score'];oldparts=[]
     for y in orig:
      ts=np.asarray(y['times']);fs=np.asarray(y['frequencies']);inside=ts[(ts>=x['start'])&(ts<=x['end'])]
      if len(inside): oldparts.append({'score':y['score'],'duration_s':len(ts)*opt.HOP,'start':y['start'],'end':y['end'],'matches':bool(truth and opt.actual_match(y,truth,shape))})
     info.append({'score':score,'above_threshold':score>cut,'components':x['parts'],'support_duration_s':x['support_frames']*opt.HOP,'span_s':x['end']-x['start'],'hit':hit,'coverage':opt.coverage(x,truth,shape) if truth else None,'component_peaks':oldparts})
    rows.append({'source':Path(item['file']).stem,'group':item['location_group'],'offset':off,'condition':cond,'shape':shape,'orig_count':len(orig),'joined_count':len(merged),'old_alerts':old_alert,'slots':slots,'joins':info})
  print('DONE',item['location_group'],Path(item['file']).name,flush=True)
summary={'validation_cases':len(rows),'chirp_cases':sum(x['shape']=='chirp' for x in rows),'bg_cases':sum(x['shape']=='background' for x in rows),'total_joins':sum(x['joined_count'] for x in rows),'chirp_joins':sum(x['joined_count'] for x in rows if x['shape']=='chirp'),'bg_joins':sum(x['joined_count'] for x in rows if x['shape']=='background'),'joined_hit_count':sum(j['hit'] for x in rows for j in x['joins']),'joined_hits_above_cut':sum(j['hit'] and j['above_threshold'] for x in rows for j in x['joins']),'bg_joins_above_cut':sum(j['above_threshold'] for x in rows if x['shape']=='background' for j in x['joins']),'chirp_joins_above_cut':sum(j['above_threshold'] for x in rows if x['shape']=='chirp' for j in x['joins'])}
OUT.write_text(json.dumps({'summary':summary,'threshold':cut,'rows':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('LINK_DIAGNOSTIC_OK',json.dumps(summary),flush=True)
