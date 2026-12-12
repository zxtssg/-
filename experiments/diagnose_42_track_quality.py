"""Reproduce 42 matched-but-missed cases and paired no-injection background."""
from pathlib import Path
import sys,json,statistics,collections
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr, isd_weak_stage1_diagnosis as diag, stereo_locator_adaptive as det
import stereo_spectral_track_all_candidates as ridge
from evaluate_track_unified import unified_match
from diagnose_track_hits_and_background import get_case,score_track
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_track_test';OUT=ART/'track_miss_42_quality.json'
if OUT.exists(): raise FileExistsError(OUT)
prev=json.loads((ART/'track_misses_diagnosis.json').read_text(encoding='utf8'));items={x['id']:x for x in json.loads((DATA/'manifest.json').read_text(encoding='utf8'))['files']};cut=prev['threshold']; rows=[]
for row in prev['rows']:
 if not row['matching_candidates']:continue
 clip,digest,freq,start,ch=get_case(items[row['source']],row['offset']);raw,truth=diag.build_at_snr(clip,'chirp',row['condition'],freq,start,ch,-25.);check,bg,_=tr.build(clip,digest,row['offset'],'chirp',row['condition'],freq,start,ch);assert check==raw
 wave,_=det.read_audio(raw); bgwave,_=det.read_audio(bg); tracks=ridge.tracks(wave); background=ridge.tracks(bgwave)
 matched=[(i,x) for i,x in enumerate(tracks) if unified_match(x,truth,'chirp',True)]; assert matched
 def details(pair):
  i,c=pair; m=score_track(c,truth); t=np.array(c['times']); f=np.array(c['frequencies']); expected=truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(t-truth['start'])/(truth['end']-truth['start']); m['observed_matched_points']=int(((t>=truth['start'])&(t<=truth['end'])&(abs(f-expected)<=60)).sum());m['rank']=i+1;return m
 best_score=details(matched[0]);best_coverage=max((details(p) for p in matched),key=lambda x:x['coverage'])
 bgmatches=[details((i,x)) for i,x in enumerate(background) if unified_match(x,truth,'chirp',True)]
 rows.append({'source':row['source'],'site':row['site'],'offset':row['offset'],'condition':row['condition'],'category':row['category'],'best_score_match':best_score,'best_coverage_match':best_coverage,'background_max_score':background[0]['score'] if background else 0.,'background_top3_above_threshold':sum(x['score']>cut for x in background[:3]),'background_matching_tracks':len(bgmatches),'background_best_coverage':max((x['coverage'] for x in bgmatches),default=0.),'background_match_above_threshold':any(x['score']>cut for x in bgmatches)})
 print('DONE',len(rows),flush=True)
assert len(rows)==42
summ={'cases':len(rows),'categories':dict(collections.Counter(x['category'] for x in rows)),'threshold':cut,'best_score_median_coverage':statistics.median(x['best_score_match']['coverage'] for x in rows),'best_score_coverage_under_10pct':sum(x['best_score_match']['coverage']<.1 for x in rows),'best_score_coverage_at_least_25pct':sum(x['best_score_match']['coverage']>=.25 for x in rows),'best_score_coverage_at_least_50pct':sum(x['best_score_match']['coverage']>=.5 for x in rows),'best_coverage_at_least_50pct':sum(x['best_coverage_match']['coverage']>=.5 for x in rows),'best_score_observed_points_median':statistics.median(x['best_score_match']['observed_matched_points'] for x in rows),'best_score_median':statistics.median(x['best_score_match']['score'] for x in rows),'best_score_rank_median':statistics.median(x['best_score_match']['rank'] for x in rows),'paired_background_matching_any_rank':sum(x['background_matching_tracks']>0 for x in rows),'paired_background_match_at_least_50pct':sum(x['background_best_coverage']>=.5 for x in rows),'paired_background_match_above_threshold':sum(x['background_match_above_threshold'] for x in rows),'paired_bg_top3_above_threshold':sum(x['background_top3_above_threshold']>0 for x in rows)}
for cat in ('matching_outside_top3','top3_matching_below_threshold'):
 subset=[x for x in rows if x['category']==cat];summ[cat]={'n':len(subset),'best_score_coverage_median':statistics.median(x['best_score_match']['coverage'] for x in subset),'best_score_coverage_at_least_50pct':sum(x['best_score_match']['coverage']>=.5 for x in subset),'best_score_median':statistics.median(x['best_score_match']['score'] for x in subset),'paired_bg_match_any':sum(x['background_matching_tracks']>0 for x in subset)}
OUT.write_text(json.dumps({'note':'Post-hoc, correlated artificial -25dB injections, same paired background, all matching tracks; score best vs coverage oracle. 3-point match and interpolated coverage may be chance background; background has no injected target, matching here is coincidence, but can contain natural unknown events. No thresholds tuned.','summary':summ,'rows':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(summ,ensure_ascii=False),flush=True)
