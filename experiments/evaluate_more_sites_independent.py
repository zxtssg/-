"""Frozen multi-site ISD comparison, independent of Venice test (never retrains)."""
from pathlib import Path
import sys,json,hashlib
from concurrent.futures import ThreadPoolExecutor
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import fetch_isd_london_subset as fetch
import isd_weak_train_validation as tr
import stereo_locator_adaptive as det
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';D=ROOT/'experiments/datasets/isd_more_sites_independent';D.mkdir(exist_ok=True,parents=True)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
freeze=json.loads((ART/'more_sites_independent_freeze.json').read_text(encoding='utf8'))
for path,h in freeze['hashes'].items():
 if sha(ROOT/path)!=h:raise ValueError('frozen input changed: '+path)
outfile=ART/'more_sites_independent_results.json'
if outfile.exists():raise FileExistsError(outfile)
model=json.loads((ART/'isd_weak_train_validation.json').read_text(encoding='utf8'))['temporal_model'];base=json.loads((ART/'model.json').read_text(encoding='utf8'));cut_a=freeze['base_threshold'];cut_b=freeze['temporal_threshold']
fetch.DEST=D;fetch.AUDIO=D/'audio';fetch.SPLIT.update({s:'independent' for s in freeze['sites']})
indexes={name:fetch.index(name,fetch.ARCHIVES[name]) for name in sorted(set(freeze['sites'].values()))}
choices=[]
for site,name in freeze['sites'].items():
 entries=sorted((e for e in indexes[name] if e['member'].startswith(name[:-4]+'/') and '/'+site+'/' in e['member']),key=lambda x:x['member']);seen=set()
 for entry in entries:
  key=(entry['crc'],entry['size'])
  if key not in seen:choices.append((name,site,entry));seen.add(key)
  if len(seen)==freeze['recordings_per_site']:break
 if len(seen)!=freeze['recordings_per_site']:raise ValueError('insufficient files '+site)
print('PRESELECTED',[(s,e['member']) for _,s,e in choices],flush=True)
def download(args):
 name,site,entry=args;rec=fetch.download(name,site,entry);print('DOWNLOADED',site,entry['member'],flush=True);return rec
with ThreadPoolExecutor(max_workers=4) as pool:items=list(pool.map(download,choices))
oldfiles=[f for f in (ROOT/'experiments/datasets').rglob('*.wav') if D not in f.parents];oldhash={sha(f) for f in oldfiles};seen=set()
for item in items:
 if item['sha256'] in seen or item['sha256'] in oldhash:raise ValueError('audio duplicate '+item['file'])
 seen.add(item['sha256'])
if len(items)!=len(freeze['sites'])*freeze['recordings_per_site']:raise AssertionError('incomplete sample')
manifest={'source':'https://doi.org/10.5281/zenodo.10639661','license':'CC BY 4.0','selection':freeze['selection'],'old_wav_count_checked':len(oldfiles),'files':items,'archive_indexes':{n:fetch.ARCHIVES[n]['central_directory_sha256'] for n in indexes}}
(D/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
rows=[];excluded=[]; snrs=[]
for item in items:
 p=D/item['file'];digest=sha(p);assert digest==item['sha256'];audio=audio_from_file(p)
 for off in (0,9,18):
  clip=audio[off*tr.RATE:(off+8)*tr.RATE]
  if len(clip)!=8*tr.RATE:excluded.append({'file':item['file'],'offset':off});continue
  rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-calibrated-v1:{digest}:{off}'.encode()).digest()[:8],'big')); freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
  for cond in tr.COND:
   for shape in (*tr.SHAPES,'background'):
    raw,bg,truth=tr.build(clip,digest,off,shape if shape!='background' else 'tone',cond,freq,start,ch)
    if shape=='background':raw=bg;truth=None
    else:snrs.append(truth['snr_db'])
    lists=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48);a=tr.ranker.scores(pool,base); audio2,_=det.read_audio(raw); features=[tr.vector(c,audio2).tolist() for c in pool];b=tr.scores({'features':features},model);margin=np.maximum((np.asarray(a)-cut_a)/(1-cut_a),(np.asarray(b)-cut_b)/(1-cut_b));ia=np.argsort(-np.asarray(a))[:3];iu=np.argsort(-margin)[:3];labels=np.array([tr.is_hit(c,truth,shape) for c in pool],dtype=bool) if truth else np.zeros(len(pool),dtype=bool)
    if shape=='background':oldalert=bool(np.any(np.asarray(a)[ia]>cut_a));newalert=bool(np.any(margin[iu]>0));oldhit=newhit=False
    else:oldhit=bool(np.any(labels[ia] & (np.asarray(a)[ia]>cut_a)));newhit=bool(np.any(labels[iu] & (margin[iu]>0)));oldalert=newalert=False
    rows.append({'site':item['location_group'],'source':Path(item['file']).stem,'offset':off,'condition':cond,'shape':shape,'pool_hit':bool(labels.any()),'baseline_hit':oldhit,'combined_hit':newhit,'baseline_background_alert':oldalert,'combined_background_alert':newalert})
 print('EVALUATED',item['file'],flush=True)
summary={}
for shape in (*tr.SHAPES,'background'):
 q=[x for x in rows if x['shape']==shape];summary[shape]={'cases':len(q),'pool_hits':sum(x['pool_hit'] for x in q),'baseline_hits':sum(x['baseline_hit'] for x in q),'combined_hits':sum(x['combined_hit'] for x in q),'baseline_alerts':sum(x['baseline_background_alert'] for x in q),'combined_alerts':sum(x['combined_background_alert'] for x in q),'gained':sum(x['combined_hit'] and not x['baseline_hit'] for x in q),'lost':sum(x['baseline_hit'] and not x['combined_hit'] for x in q),'new_background_alerts':sum(x['combined_background_alert'] and not x['baseline_background_alert'] for x in q)}
by_site={}
for site in freeze['sites']:
 by_site[site]={}
 for shape in (*tr.SHAPES,'background'):
  q=[x for x in rows if x['site']==site and x['shape']==shape]
  by_site[site][shape]={'cases':len(q),'pool_hits':sum(x['pool_hit'] for x in q),'baseline_hits':sum(x['baseline_hit'] for x in q),'combined_hits':sum(x['combined_hit'] for x in q),'baseline_alerts':sum(x['baseline_background_alert'] for x in q),'combined_alerts':sum(x['combined_background_alert'] for x in q),'gained':sum(x['combined_hit'] and not x['baseline_hit'] for x in q),'lost':sum(x['baseline_hit'] and not x['combined_hit'] for x in q),'new_background_alerts':sum(x['combined_background_alert'] and not x['baseline_background_alert'] for x in q)}
out={'note':'One-shot new ISD sites; injected synthetic signals; correlated windows and conditions. Same dataset, not cross-dataset validation.','freeze_sha256':sha(ART/'more_sites_independent_freeze.json'),'manifest':str(D/'manifest.json'),'snr_min':min(snrs),'snr_max':max(snrs),'excluded':excluded,'summary':summary,'by_site':by_site,'rows':rows}
outfile.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print('MORE_SITES_OK',len(items),len(rows),json.dumps(summary),flush=True)
