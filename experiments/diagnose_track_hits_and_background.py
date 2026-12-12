"""Reproduce fixed-rule hits and background alert for descriptive diagnostics only."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from scipy import signal
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr
import isd_weak_stage1_diagnosis as diag
import stereo_locator_adaptive as det
import stereo_spectral_track_baseline as ridge
from evaluate_track_unified import unified_match
from generate_ihta_low_alert_cases import audio_from_file
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_track_test';OUT=ART/'track_hits_diagnosis.json'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def score_track(c,truth):
 t0=ridge.NFFT/(2*tr.RATE);hop=ridge.HOP/tr.RATE
 allgrid=t0+np.arange(int(np.floor((truth['end']-t0)/hop))+1)*hop;grid=allgrid[(allgrid>=truth['start'])&(allgrid<=truth['end'])]
 inside=(grid>=c['start'])&(grid<=c['end']);target=truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(grid-truth['start'])/(truth['end']-truth['start'])
 f=np.full(len(grid),np.nan);f[inside]=np.interp(grid[inside],c['times'],c['frequencies']);error=np.abs(f-target);matched=inside&(error<=60)
 runs=np.diff(np.flatnonzero(np.r_[True,matched[1:]!=matched[:-1],True]));length=max((int(n) for n, flag in zip(runs,matched[np.r_[0,np.flatnonzero(matched[1:]!=matched[:-1])+1]]) if flag),default=0) if len(matched) else 0
 return {'points_total':int(len(grid)),'points_inside':int(inside.sum()),'points_matched':int(matched.sum()),'coverage':float(matched.sum()/len(grid)),'longest_matched_s':float(length*hop),'track_inside_s':float(inside.sum()*hop),'median_freq_error_hz':float(np.median(error[inside])) if inside.any() else None,'score':c['score'],'start':c['start'],'end':c['end'],'channel':c['channel'],'support_frames':c['support_frames'],'frequency_min_hz':min(c['frequencies']),'frequency_max_hz':max(c['frequencies'])}
def get_case(item,offset):
 p=DATA/item['file'];digest=sha(p);assert digest==item['sha256'];audio=audio_from_file(p);clip=audio[offset*tr.RATE:(offset+8)*tr.RATE];assert len(clip)==8*tr.RATE
 rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{offset}'.encode()).digest()[:8],'big'))
 return clip,digest,float(rng.uniform(450,3900)),float(rng.uniform(2,5.7)),int(rng.integers(0,2))
def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'track_unified_freeze.json').read_text(encoding='utf8'))
 for path,h in freeze['hashes'].items():
  if sha(ROOT/path)!=h:raise ValueError('frozen input changed '+path)
 previous=json.loads((ART/'track_unified_results.json').read_text(encoding='utf8'));cut=float(previous['thresholds']['track']);manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));items={x['id']:x for x in manifest['files']}
 gains=[x for x in previous['rows'] if x['split']=='independent' and x['shape']=='chirp' and x['combined_hit'] and not x['old_hit']];assert len(gains)==25
 results=[];plot_candidates=[]
 for n,row in enumerate(gains):
  clip,digest,freq,start,ch=get_case(items[row['source']],row['offset']);raw,truth=diag.build_at_snr(clip,'chirp',row['condition'],freq,start,ch,-25.)
  check,bg,truth2=tr.build(clip,digest,row['offset'],'chirp',row['condition'],freq,start,ch);assert raw==check and abs(truth['start']-truth2['start'])<1e-9
  audio,_=det.read_audio(raw);bg_audio,_=det.read_audio(bg);tracks=ridge.tracks(audio);bgtracks=ridge.tracks(bg_audio)
  li=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(li['original'],li['adjusted'],max_candidates=48);sc=tr.ranker.scores(pool,tr.BASE);ix=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];old_alert_count=sum(sc[i]>tr.BASE_CUT for i in ix)
  emitted=[t for t in tracks if t['score']>cut][:max(0,3-old_alert_count)];matched=[x for x in emitted if unified_match(x,truth,'chirp',True)];assert matched, row
  measured=[(score_track(x,truth),x) for x in matched];measured.sort(key=lambda x:(x[0]['coverage'],x[0]['score']),reverse=True);measure,chosen=measured[0]
  bgmatched=[score_track(t,truth) for t in bgtracks if unified_match(t,truth,'chirp',True)];bgmatched.sort(key=lambda x:x['coverage'],reverse=True)
  result={'source':row['source'],'site':row['site'],'offset':row['offset'],'condition':row['condition'],'truth':truth,'emitted_matched_count':len(matched),'diagnostic_best_matching_track':measure,'paired_background_match':bgmatched[0] if bgmatched else None,'paired_background_has_matching_above_threshold':any(x['score']>cut for x in bgmatched)}
  results.append(result);plot_candidates.append((measure['coverage'],audio,truth,chosen,row));print('HIT_REPLAY',n+1,row['source'],row['offset'],row['condition'],round(measure['coverage'],3),flush=True)
 target=[x for x in previous['rows'] if x['split']=='independent' and x['shape']=='background' and x['combined_alert'] and not x['old_alert']];assert len(target)==1;row=target[0];clip,digest,freq,start,ch=get_case(items[row['source']],row['offset']);bycond={};plot_bg=None
 for cond in tr.COND:
  _,bg,_=tr.build(clip,digest,row['offset'],'tone',cond,freq,start,ch);audio,_=det.read_audio(bg);tracks=ridge.tracks(audio);li=det.candidate_lists(bg,profile='sensitive',limit=24);pool=det.pool(li['original'],li['adjusted'],max_candidates=48);scores=tr.ranker.scores(pool,tr.BASE);order=sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3];oldabove=[i for i in order if scores[i]>tr.BASE_CUT];kept=[t for t in tracks if t['score']>cut][:max(0,3-len(oldabove))]
  simplified=[]
  for c in tracks:
   freqs=np.asarray(c['frequencies']);times=np.asarray(c['times']);slope=float(np.polyfit(times,freqs,1)[0]) if len(times)>1 else 0
   simplified.append({'score':c['score'],'start':c['start'],'end':c['end'],'duration_s':c['end']-c['start']+ridge.HOP/tr.RATE,'channel':c['channel'],'frequency_min_hz':float(freqs.min()),'frequency_max_hz':float(freqs.max()),'linear_slope_hz_per_s':slope,'support_frames':c['support_frames'],'mean_prominence_db':c['mean_prominence_db'],'mean_channel_difference':c['mean_channel_difference'],'threshold_exceeded':c['score']>cut})
  bycond[cond]={'old_alert_count':len(oldabove),'track_alert_count':len(kept),'tracks':simplified}
  if cond==row['condition']:assert kept;plot_bg=(audio,kept[0]);
 assert bycond[row['condition']]['track_alert_count']>0
 cover=np.array([x['diagnostic_best_matching_track']['coverage'] for x in results]);points=np.array([x['diagnostic_best_matching_track']['points_matched'] for x in results]);longest=np.array([x['diagnostic_best_matching_track']['longest_matched_s'] for x in results])
 summary={'cases':len(results),'independent_sources':len({x['source'] for x in results}),'independent_windows':len({(x['source'],x['offset']) for x in results}),'coverage_min':float(cover.min()),'coverage_median':float(np.median(cover)),'coverage_max':float(cover.max()),'at_least_10pct':int((cover>=.1).sum()),'at_least_25pct':int((cover>=.25).sum()),'at_least_50pct':int((cover>=.5).sum()),'longest_run_median_s':float(np.median(longest)),'matched_points_median':float(np.median(points)),'background_matching_candidates':sum(x['paired_background_match'] is not None for x in results),'background_matching_above_threshold':sum(x['paired_background_has_matching_above_threshold'] for x in results),'multiple_matched_tracks':sum(x['emitted_matched_count']>1 for x in results)}
 # Images show selected tracks and ground truth, not automated sound-source classification.
 import matplotlib;matplotlib.use('Agg');import matplotlib.pyplot as plt
 plot_candidates.sort(key=lambda x:x[0]);pick=[plot_candidates[0],plot_candidates[len(plot_candidates)//2],plot_candidates[-1]]
 fig,axes=plt.subplots(4,1,figsize=(12,12),constrained_layout=True)
 for ax,(cov,a,truth,c,rr) in zip(axes[:3],pick):
  ch=0 if c['channel']=='left' else 1;f,t,z=signal.stft(a[:,ch],tr.RATE,nperseg=1024,noverlap=768,boundary=None);db=20*np.log10(np.abs(z)+1e-8);vmax=float(np.percentile(db,99.6));ax.pcolormesh(t,f,db,shading='auto',cmap='magma',vmin=vmax-55,vmax=vmax);ax.plot(c['times'],c['frequencies'],color='cyan',lw=2,label='reported track');ax.plot([truth['start'],truth['end']],[truth['frequency_min_hz'],truth['frequency_max_hz']],color='lime',lw=1.5,ls='--',label='injected truth');ax.set_xlim(max(0,truth['start']-0.5),min(8,truth['end']+.5));ax.set_ylim(max(0,truth['frequency_min_hz']-300),min(5000,truth['frequency_max_hz']+300));ax.set_title(f"{rr['source']} / {rr['condition']} / matched coverage {cov:.1%}");ax.set_ylabel('Hz');ax.legend(loc='upper left')
 a,c=plot_bg;ch=0 if c['channel']=='left' else 1;f,t,z=signal.stft(a[:,ch],tr.RATE,nperseg=1024,noverlap=768,boundary=None);db=20*np.log10(np.abs(z)+1e-8);vmax=float(np.percentile(db,99.6));axes[3].pcolormesh(t,f,db,shading='auto',cmap='magma',vmin=vmax-55,vmax=vmax);axes[3].plot(c['times'],c['frequencies'],color='cyan',lw=2);axes[3].set_ylim(max(0,min(c['frequencies'])-500),min(5000,max(c['frequencies'])+500));axes[3].set_xlim(max(0,c['start']-.5),min(8,c['end']+.5));axes[3].set_title(f"Background alert: R0110 / right_055 / score {c['score']:.2f}");axes[3].set_ylabel('Hz');axes[3].set_xlabel('Time in 8-second clip (s)')
 img=ART/'track_hits_diagnosis_examples.png';fig.savefig(img,dpi=140);plt.close(fig)
 out={'note':'Post-hoc descriptive diagnosis only. Matching 3 points is permissive; background is unannotated; source identity is not established. Cases are correlated, no algorithm tuning. Best coverage among emitted matching tracks; audio regenerated and paired against no-injection background.','prior_results_sha256':sha(ART/'track_unified_results.json'),'track_threshold':cut,'background_alert_case':row,'background_condition_comparison':bycond,'hit_summary':summary,'hit_details':results,'plot':str(img)}
 OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('DIAGNOSIS_OK',json.dumps(summary), 'BACKGROUND',json.dumps(bycond),flush=True)
if __name__=='__main__':main()
