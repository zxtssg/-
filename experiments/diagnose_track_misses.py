"""Post-hoc stage diagnosis of 47 frozen independent chirp misses, no tuning."""
from pathlib import Path
import sys,json,hashlib,collections
import numpy as np
from scipy import signal,ndimage
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr
import isd_weak_stage1_diagnosis as diag
import stereo_locator_adaptive as det
import stereo_spectral_track_baseline as ridge
import stereo_spectral_track_all_candidates as allridge
from evaluate_track_unified import unified_match
from diagnose_track_hits_and_background import get_case,score_track
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_track_test';OUT=ART/'track_misses_diagnosis.json'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def active_on_truth(audio,truth):
 """Diagnostic only: count activated local maxima near the known injected contour."""
 f,t,z=signal.stft(audio.T,tr.RATE,nperseg=ridge.NFFT,noverlap=ridge.NFFT-ridge.HOP,boundary=None,padded=False,axis=-1);mag=np.abs(z);peak=np.max(mag,axis=0);back=ndimage.median_filter(peak,size=(31,1),mode='nearest');prom=20*np.log10((peak+1e-8)/(back+1e-8));diff=np.abs(mag[0]-mag[1])/(mag[0]+mag[1]+1e-9);maxima=peak>=ndimage.maximum_filter1d(peak,size=3,axis=0,mode='nearest');active=(f[:,None]>=150)&(f[:,None]<=5000)&maxima&(prom>=4.5)&(diff>=.15)&(peak>max(float(np.median(peak))*1.3,1e-5));inside=(t>=truth['start'])&(t<=truth['end']);wanted=truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(t-truth['start'])/(truth['end']-truth['start']);near=np.abs(f[:,None]-wanted[None,:])<=60;hits=np.any(active & near,axis=0)&inside;steps=np.flatnonzero(inside);v=hits[steps];best=0;run=0
 for x in v:
  run=run+1 if x else 0;best=max(best,run)
 return {'truth_frames':int(len(steps)),'active_near_truth_frames':int(v.sum()),'longest_consecutive_active_near_truth_frames':int(best),'note':'Presence of some eligible spectral peak near truth, not proof the same peak links or has target channel.'}
def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'track_unified_freeze.json').read_text(encoding='utf8'))
 for path,h in freeze['hashes'].items():
  if sha(ROOT/path)!=h:raise ValueError('frozen input changed '+path)
 source=(ROOT/'experiments/stereo_spectral_track_baseline.py').read_text(encoding='utf-8-sig');instrument=(ROOT/'experiments/stereo_spectral_track_all_candidates.py').read_text(encoding='utf8');assert instrument==source.replace('    return found[:3]','    return found  # Diagnostic copy only: expose every sorted candidate.')
 prior=json.loads((ART/'track_unified_results.json').read_text(encoding='utf8'));cut=prior['thresholds']['track'];items={x['id']:x for x in json.loads((DATA/'manifest.json').read_text(encoding='utf8'))['files']};miss=[x for x in prior['rows'] if x['split']=='independent' and x['shape']=='chirp' and not x['combined_hit']];assert len(miss)==47
 rows=[]
 for n,row in enumerate(miss):
  clip,digest,freq,start,ch=get_case(items[row['source']],row['offset']);raw,truth=diag.build_at_snr(clip,'chirp',row['condition'],freq,start,ch,-25.);check,_,_=tr.build(clip,digest,row['offset'],'chirp',row['condition'],freq,start,ch);assert raw==check
  audio,_=det.read_audio(raw);top=ridge.tracks(audio);all_tracks=allridge.tracks(audio);assert top==all_tracks[:3]
  lists=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);order=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];oldabove=[i for i in order if scores[i]>tr.BASE_CUT];oldhit=any(unified_match(pool[i],truth,'chirp',False) for i in oldabove);assert oldhit==row['old_hit']
  matching=[(i,c) for i,c in enumerate(all_tracks) if unified_match(c,truth,'chirp',True)];topmatching=[(i,c) for i,c in matching if i<3];eligible=[(i,c) for i,c in topmatching if c['score']>cut];slots=max(0,3-len(oldabove));emitted=[i for i,c in enumerate(top) if c['score']>cut][:slots];newhit=any(unified_match(top[i],truth,'chirp',True) for i in emitted);assert (oldhit or newhit)==row['combined_hit']==False
  if not matching:category='no_matching_candidate'
  elif not topmatching:category='matching_outside_top3'
  elif not eligible:category='top3_matching_below_threshold'
  else:category='above_threshold_but_no_output_slot'
  ignore_channel=[(i,c) for i,c in enumerate(all_tracks) if unified_match(dict(c,channel=truth['channel']),truth,'chirp',True)]
  best=max(matching,key=lambda x:x[1]['score']) if matching else None
  same_target=active_on_truth(audio,truth)
  rows.append({'source':row['source'],'site':row['site'],'offset':row['offset'],'condition':row['condition'],'truth':truth,'category':category,'candidate_count_all':len(all_tracks),'matching_candidates':len(matching),'matching_if_ignore_channel':len(ignore_channel),'best_matching_rank':best[0]+1 if best else None,'best_matching_track':score_track(best[1],truth) if best else None,'top3_scores':[x['score'] for x in top],'old_alert_count':len(oldabove),'track_slots':slots,'threshold':cut,'active_near_truth':same_target})
  print('MISS_REPLAY',n+1,row['source'],row['offset'],row['condition'],category,flush=True)
 counts=dict(collections.Counter(x['category'] for x in rows));summary={'cases':len(rows),'categories':counts,'sources':len({x['source'] for x in rows}),'distinct_windows':len({(x['source'],x['offset']) for x in rows}),'no_match_but_wrong_channel_match':sum(x['category']=='no_matching_candidate' and x['matching_if_ignore_channel']>0 for x in rows),'matching_below_any_rank':sum(x['matching_candidates']>0 for x in rows),'matched_candidate_coverage_at_least_50pct':sum(x['best_matching_track'] is not None and x['best_matching_track']['coverage']>=.5 for x in rows),'no_match_near_truth_active_median':float(np.median([x['active_near_truth']['active_near_truth_frames'] for x in rows if x['category']=='no_matching_candidate'])) if any(x['category']=='no_matching_candidate' for x in rows) else None}
 out={'note':'Post-hoc diagnosis of previously seen independent set, correlated windows/channel conditions; no algorithm or thresholds changed. No matching candidate means none among candidates meeting original minimum support and channel+time+frequency predicate, not absence of every spectral fragment. Full-list copy differs only in return limit; original top3 verified on each case.','threshold':cut,'prior_results_sha256':sha(ART/'track_unified_results.json'),'original_detector_sha256':sha(ROOT/'experiments/stereo_spectral_track_baseline.py'),'instrumented_detector_sha256':sha(ROOT/'experiments/stereo_spectral_track_all_candidates.py'),'summary':summary,'rows':rows}
 OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('MISSES_DIAGNOSIS_OK',json.dumps(summary),flush=True)
if __name__=='__main__':main()
