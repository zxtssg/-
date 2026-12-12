"""One-shot frozen evaluation on held-out ISD test-location groups."""
from pathlib import Path
import hashlib,json
import numpy as np
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'experiments'/'adaptive_study';DATA=ROOT/'experiments'/'datasets'/'isd_expansion'
import isd_weak_train_validation as tr
from generate_ihta_low_alert_cases import audio_from_file
import stereo_locator_adaptive as det

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 freeze=json.loads((ART/'isd_weak_holdout_freeze.json').read_text(encoding='utf8'));fsha=sha(ART/'isd_weak_holdout_freeze.json');mani=json.loads((DATA/'manifest.json').read_text(encoding='utf8'))
 assert sha(DATA/'manifest.json')==freeze['dataset_manifest_sha256'];assert sha(ROOT/'experiments'/'isd_weak_train_validation.py')==freeze['training_script_sha256'];assert sha(ART/'isd_weak_train_validation.json')==freeze['training_validation_report_sha256'];assert sha(ART/'model.json')==freeze['baseline_model_sha256'];assert sha(ROOT/'backend'/'stereo_locator_adaptive.py')==freeze['detector_sha256'];assert sha(ROOT/'backend'/'stereo_adaptive_ranker.py')==freeze['ranker_sha256']
 items=[x for x in mani['files'] if x['split']=='test'];assert len(items)==18 and [x['sha256'] for x in items]==freeze['heldout_source_sha256']
 base=json.loads((ART/'model.json').read_text(encoding='utf8'));model=freeze['frozen_model'];cut=float(freeze['frozen_threshold']);rows=[];snrs=[];excluded=[]
 for item in items:
  p=DATA/item['file'];digest=sha(p);assert digest==item['sha256'];audio=audio_from_file(p)
  for offset in (0,9,18):
   x=audio[offset*tr.RATE:(offset+8)*tr.RATE]
   if len(x)!=8*tr.RATE:
    excluded.append({'source':item['id'] if 'id' in item else Path(item['file']).stem,'offset_s':offset,'reason':'recording shorter than requested 8-second clip'});continue
   seed=int.from_bytes(hashlib.sha256(f"isd-calibrated-v1:{digest}:{offset}".encode()).digest()[:8],'big');rng=np.random.default_rng(seed);freq=float(rng.uniform(450,3900));start=float(rng.uniform(2.,5.7));ch=int(rng.integers(0,2))
   for cond in tr.COND:
    for shape in tr.SHAPES:
     raw,bgraw,truth=tr.build(x,digest,offset,shape,cond,freq,start,ch);snrs.append(truth['snr_db']);lists=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48);sig,_=det.read_audio(raw);vectors=[tr.vector(c,sig).tolist() for c in pool];labels=[int(tr.is_hit(c,truth,shape)) for c in pool];scores=tr.ranker.scores(pool,base)
     source_id=Path(item['file']).stem
     rows.append({'source':source_id,'city':item['city'],'location_group':item['location_group'],'offset_s':offset,'condition':cond,'shape':shape,'features':vectors,'labels':labels,'base_scores':scores})
    ls=det.candidate_lists(bgraw,profile='sensitive',limit=24);bp=det.pool(ls['original'],ls['adjusted'],max_candidates=48);ba,_=det.read_audio(bgraw);rows.append({'source':Path(item['file']).stem,'city':item['city'],'location_group':item['location_group'],'offset_s':offset,'condition':cond,'shape':'background','features':[tr.vector(c,ba).tolist() for c in bp],'labels':[0]*len(bp),'base_scores':tr.ranker.scores(bp,base)})
  print('TEST_SOURCE_EVALUATED',item['city'],item['location_group'],Path(item['file']).stem,flush=True)
 def evaluate(eval_model,threshold):
  out={}
  for cond in tr.COND:
   out[cond]={}
   for shape in (*tr.SHAPES,'background'):
    gg=[q for q in rows if q['condition']==cond and q['shape']==shape];hit=poolhit=top=alert=0
    for q in gg:
     sc=q['base_scores'] if eval_model is None else tr.scores(q,eval_model);ix=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];above=[i for i in ix if sc[i]>threshold]
     if shape=='background':alert+=bool(above)
     else:poolhit+=any(q['labels']);top+=any(q['labels'][i] for i in ix);hit+=any(q['labels'][i] for i in above)
    out[cond][shape]={'cases':len(gg),'pool_hits':poolhit,'top3_hits':top,'final_hits':hit,'background_alerts':alert}
  return out
 # A and B are compared at their frozen thresholds; B's threshold came from train/validation only.
 A=evaluate(None,float(base['threshold']));B=evaluate(model,cut)
 report={'note':'One-shot test after freeze. Threshold/model were not changed. 18 held-out WAVs were opened now. Synthetic weak targets only; clips from a source are correlated. Short clips unable to provide 8 seconds at offset were excluded.','freeze_sha256':fsha,'heldout_sources':items,'opened_test_recordings':len(items),'test_groups':freeze['heldout_groups'],'excluded_clips':excluded,'test_cases':len(rows),'pcm16_snr_db':{'count':len(snrs),'min':float(min(snrs)),'max':float(max(snrs)),'mean':float(np.mean(snrs)),'max_abs_error_from_minus25':float(max(abs(s+25) for s in snrs))},'frozen_threshold':cut,'baseline_threshold':base['threshold'],'baseline':A,'temporal':B,'details':rows}
 out=ART/'isd_weak_holdout_results.json'
 if out.exists():raise FileExistsError(out)
 out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print('HOLDOUT_EVAL_OK',len(items),'recordings',len(rows),'cases','threshold',cut,'snr',report['pcm16_snr_db'])
 for cond in tr.COND:
  print(cond,[(s,A[cond][s]['final_hits'],B[cond][s]['final_hits']) for s in tr.SHAPES], 'background',A[cond]['background']['background_alerts'],'->',B[cond]['background']['background_alerts'])
if __name__=='__main__':main()
