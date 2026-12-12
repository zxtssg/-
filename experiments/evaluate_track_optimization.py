"""Train-bg-calibrated validation-only track rescoring/linking comparison."""
from pathlib import Path
import sys,json,hashlib,collections
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr
import isd_weak_stage1_diagnosis as diag
import stereo_locator_adaptive as det
import stereo_spectral_track_all_candidates as detector
import stereo_spectral_track_baseline as original
import stereo_track_optimization_experiment as opt
from evaluate_track_unified import unified_match
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/isd_expansion';OUT=ART/'track_optimization_validation.json'
MODES=('rescore','link','link_rescore')
def encode(tracks,truth,shape,mode):
 choices=opt.link_fragments(tracks) if mode in ('link','link_rescore') else tracks
 values=[opt.rescored(x) if mode in ('rescore','link_rescore') else x['score'] for x in choices]
 ids=sorted(range(len(values)),key=lambda i:values[i],reverse=True)[:3]
 return [{'score':float(values[i]),'hit':bool(opt.actual_match(choices[i],truth,shape)) if truth else False,'coverage':opt.coverage(choices[i],truth,shape) if truth else 0.,'parts':choices[i].get('parts',1)} for i in ids]
def base(raw,truth,shape):
 ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);sc=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];ids=[i for i in ids if sc[i]>tr.BASE_CUT];return [{'hit':bool(unified_match(pool[i],truth,shape,False)) if truth else False,'coverage':None} for i in ids]
def fixed_base(tracks,truth,shape):
 return [{'hit':bool(opt.actual_match(c,truth,shape)) if truth else False,'coverage':opt.coverage(c,truth,shape) if truth else 0.} for c in tracks[:3] if c['score']>14.851309690852496]
def main():
 if OUT.exists():raise FileExistsError(OUT)
 manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));items=[x for x in manifest['files'] if x['split'] in ('train','validation')];assert sum(x['split']=='train' for x in items)==16 and sum(x['split']=='validation' for x in items)==8
 train={m:[] for m in MODES};rows=[]
 for item in items:
  p=DATA/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p)
  for off in (0,9,18):
   clip=audio[off*tr.RATE:(off+8)*tr.RATE];assert len(clip)==8*tr.RATE;rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
   for cond in tr.COND:
    _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch)
    for shape in (('background',) if item['split']=='train' else ('tone','pulse_train','chirp','background')):
     if shape=='background':raw=bg;truth=None
     else:raw,truth=diag.build_at_snr(clip,shape,cond,freq,start,ch,-25.)
     wave,_=det.read_audio(raw);tracks=detector.tracks(wave);assert tracks[:3]==original.tracks(wave)
     variants={m:encode(tracks,truth,shape,m) for m in MODES}
     if item['split']=='train':
      for m in MODES:train[m].append(max((x['score'] for x in variants[m]),default=0.))
      continue
     old=base(raw,truth,shape);baseline=(old+fixed_base(tracks,truth,shape))[:3]
     rows.append({'source':Path(item['file']).stem,'group':item['location_group'],'offset':off,'condition':cond,'shape':shape,'baseline':baseline,'variants':variants})
  print('SOURCE_DONE',item['split'],item['location_group'],Path(item['file']).name,flush=True)
 assert all(len(v)==144 for v in train.values()) and len(rows)==288
 cuts={m:max(v) for m,v in train.items()};summary={}
 for mode in ('baseline',*MODES):
  result={}
  for shape in ('tone','pulse_train','chirp','background'):
   group=[x for x in rows if x['shape']==shape];basehits=newhits=oldalerts=newalerts=gain=lost=strong=0
   for row in group:
    baseitems=row['baseline'];extra=[] if mode=='baseline' else [x for x in row['variants'][mode] if x['score']>cuts[mode]];chosen=(baseitems+extra)[:3]
    if shape=='background':oldalerts+=int(bool(baseitems));newalerts+=int(bool(chosen))
    else:
     bh=any(x['hit'] for x in baseitems);nh=any(x['hit'] for x in chosen);basehits+=int(bh);newhits+=int(nh);gain+=int(nh and not bh);lost+=int(bh and not nh);strong+=int(any(x.get('coverage') is not None and x.get('coverage',0)>=.5 for x in chosen))
   result[shape]={'cases':len(group),'baseline_hits':basehits,'hits':newhits,'gained':gain,'lost':lost,'strong_track_hits_coverage50':strong,'baseline_background_alerts':oldalerts,'background_alerts':newalerts}
  summary[mode]=result
 out={'note':'Exploratory train-background-calibrated comparison on repeatedly used validation groups; independent sites/results not opened. Three-point target matching lenient; track coverage >=50% additional descriptive metric. Added variants keep baseline alerts first, total max3; training background 0 alerts by strict max threshold. No app changed.','train_bg_cases':144,'thresholds':cuts,'summary':summary,'rows':rows}
 OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('OPTIMIZATION_OK',json.dumps(summary,ensure_ascii=False),'CUTS',json.dumps(cuts),flush=True)
if __name__=='__main__':main()
