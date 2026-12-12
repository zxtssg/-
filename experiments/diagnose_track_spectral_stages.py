"""Diagnostic replay of frozen 47 chirp misses, stage-wise near-truth counts."""
from pathlib import Path
import sys,json,hashlib,collections
import numpy as np
from scipy import signal,ndimage
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr, isd_weak_stage1_diagnosis as diag
import stereo_locator_adaptive as det, stereo_spectral_track_all_candidates as ridge
from diagnose_track_hits_and_background import get_case
from evaluate_track_unified import unified_match
ART=ROOT/'experiments/adaptive_study'; DATA=ROOT/'experiments/datasets/urban_world_track_test'; OUT=ART/'track_miss_spectral_stages.json'
if OUT.exists(): raise FileExistsError(OUT)
prior=json.loads((ART/'track_misses_diagnosis.json').read_text(encoding='utf8')); manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8')); items={x['id']:x for x in manifest['files']}; rows=[]
for n,row in enumerate(prior['rows']):
 clip,digest,freq,start,ch=get_case(items[row['source']],row['offset']); raw,truth=diag.build_at_snr(clip,'chirp',row['condition'],freq,start,ch,-25.); audio,_=det.read_audio(raw)
 f,t,z=signal.stft(audio.T,tr.RATE,nperseg=ridge.NFFT,noverlap=ridge.NFFT-ridge.HOP,boundary=None,padded=False,axis=-1); mag=np.abs(z); peak=mag.max(axis=0); bg=ndimage.median_filter(peak,size=(31,1),mode='nearest'); prom=20*np.log10((peak+1e-8)/(bg+1e-8)); diff=np.abs(mag[0]-mag[1])/(mag[0]+mag[1]+1e-9)
 inside=(t>=truth['start'])&(t<=truth['end']); target=truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(t-truth['start'])/(truth['end']-truth['start']); near=(np.abs(f[:,None]-target[None,:])<=60)&inside[None,:]; band=(f[:,None]>=150)&(f[:,None]<=5000); maxima=peak>=ndimage.maximum_filter1d(peak,size=3,axis=0,mode='nearest'); gates=[('local_max',maxima&band),('prominence',prom>=4.5),('channel_difference',diff>=.15),('amplitude',peak>max(float(np.median(peak))*1.3,1e-5))]; masks=near.copy(); counts={}
 for name,gate in gates:
  masks &= gate; counts[name]=int(np.any(masks,axis=0).sum())
 tracks=ridge.tracks(audio); matched=[x for x in tracks if unified_match(x,truth,'chirp',True)]; same_points=0; any_points=0
 for c in tracks:
  ts=np.asarray(c['times']); fs=np.asarray(c['frequencies']); expected=truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(ts-truth['start'])/(truth['end']-truth['start']); num=int(np.sum((ts>=truth['start'])&(ts<=truth['end'])&(np.abs(fs-expected)<=60))); any_points=max(any_points,num); same_points=max(same_points,num if c['channel']==truth['channel'] else 0)
 v=np.any(masks,axis=0)[inside]; best=run=0
 for x in v: run=run+1 if x else 0;best=max(best,run)
 rows.append({'source':row['source'],'site':row['site'],'offset':row['offset'],'condition':row['condition'],'truth_frames':int(inside.sum()),'near_truth_frame_counts':counts,'longest_active_run':best,'track_count':len(tracks),'matching_track_count':len(matched),'max_near_points_same_channel':same_points,'max_near_points_any_channel':any_points,'previous_category':row['category']})
 print('DONE',n+1,flush=True)
summary={'cases':len(rows),'with_zero_active_near_truth_frames':sum(r['near_truth_frame_counts']['amplitude']==0 for r in rows),'with_1_or_2_active_frames':sum(1<=r['near_truth_frame_counts']['amplitude']<=2 for r in rows),'with_3_or_more_active_frames':sum(r['near_truth_frame_counts']['amplitude']>=3 for r in rows),'with_matching_candidate':sum(r['matching_track_count']>0 for r in rows),'no_matching_candidate_with_3_or_more_active_frames':sum(r['matching_track_count']==0 and r['near_truth_frame_counts']['amplitude']>=3 for r in rows),'no_matching_candidate_with_active_run_at_least_5':sum(r['matching_track_count']==0 and r['longest_active_run']>=5 for r in rows),'median_truth_frames':float(np.median([r['truth_frames'] for r in rows])),'median_active_frames':float(np.median([r['near_truth_frame_counts']['amplitude'] for r in rows])),'previous_categories':dict(collections.Counter(r['previous_category'] for r in rows))}
out={'note':'Repeated post-hoc analysis on prior independent set, no longer independent for future tuning. Near truth peaks may be background, not proven signal. Activated frame counts are across nearby bins, not necessarily one track or correct channel. Ordered gate counts are conditional, not causal attribution. Candidate output requires >=5 frames and one peak/frame.', 'summary':summary,'rows':rows}; OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8'); print('SUMMARY',json.dumps(summary,ensure_ascii=False),flush=True)
