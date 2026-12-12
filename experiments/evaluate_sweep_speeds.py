"""Paired sweep speed comparison; previously inspected development backgrounds."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,isd_weak_stage1_diagnosis as diag,stereo_locator_adaptive as det
import diagnose_track_hits_and_background as helper
from evaluate_sweep_channel import sweep_score,extract
from sweep_fast_gate import sweep_gate_score
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_sweep_holdout';OUT=ART/'sweep_speed_development.json'
SPEEDS=(200.,400.,800.,1200/.9);DIRECTIONS=(1,-1); HOP=256/tr.RATE; NFFT=1024

def make_chirp(x,condition,freq,start,channel,speed,direction):
 duration=.9;end=start+duration;center=float(np.clip(freq,1050.,3900.));f0=center-direction*speed*duration/2;f1=center+direction*speed*duration/2
 t=np.arange(len(x))/tr.RATE;local=np.clip(t-start,0,duration);envelope=np.clip(np.minimum((t-start)/.06,(end-t)/.06),0,1);template=envelope*np.sin(2*np.pi*(f0*local+.5*direction*speed*local**2))
 a=int(start*tr.RATE);b=int(end*tr.RATE);noise=np.sqrt(np.mean(x[a:b,channel]**2));strength=np.sqrt(np.mean(template[a:b]**2));assert min(noise,strength)>1e-9
 y=x.copy();y[:,channel]+=noise*10**(-25/20)/strength*template;scale=.95/max(float(np.max(abs(x))),float(np.max(abs(y))),1e-12);gain=np.ones(2)
 if condition=='left_055':gain[0]=.55
 elif condition=='right_055':gain[1]=.55
 bg=(np.clip(x*scale*gain,-.98,.98)*32767).astype('<i2'); sig=(np.clip(y*scale*gain,-.98,.98)*32767).astype('<i2');snr=20*np.log10((np.sqrt(np.mean((sig[a:b,channel].astype(float)-bg[a:b,channel].astype(float))**2))+1e-12)/(np.sqrt(np.mean(bg[a:b,channel].astype(float)**2))+1e-12));assert abs(snr+25)<1
 return diag.wav_bytes(sig),{'start':start,'end':end,'frequency_start_hz':f0,'frequency_end_hz':f1,'channel':('left','right')[channel],'snr_db':float(snr)}

def coverage(c,truth,is_track):
 if c['channel']!=truth['channel']:return 0,0.
 t0=NFFT/(2*tr.RATE); a=max(0,int(np.ceil((truth['start']-t0)/HOP-1e-8)));b=int(np.floor((truth['end']-t0)/HOP+1e-8));t=t0+np.arange(a,b+1)*HOP;inside=(t>=c['start'])&(t<=c['end']);expected=truth['frequency_start_hz']+(truth['frequency_end_hz']-truth['frequency_start_hz'])*(t-truth['start'])/(truth['end']-truth['start']);freq=np.interp(t,c['times'],c['frequencies']) if is_track else np.full(len(t),c['frequency_hz']);hits=inside&(abs(freq-expected)<=60);return int(hits.sum()),float(hits.mean())

def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));prior=json.loads((ART/'sweep_independent_results.json').read_text(encoding='utf8')); bgdev=json.loads((ART/'sweep_background_filter_development.json').read_text(encoding='utf8'));helper.DATA=DATA;rows=[]
 for p,h in freeze['hashes'].items():assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h
 for item in manifest['files']:
  for off in (0,9,18):
   clip,digest,freq,start,ch=helper.get_case(item,off)
   for cond in tr.COND:
    for speed in SPEEDS:
     for direction in DIRECTIONS:
      raw,truth=make_chirp(clip,cond,freq,start,ch,speed,direction);tracks=extract(raw);ls=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(ls['original'],ls['adjusted'],max_candidates=48);sc=tr.ranker.scores(pool,tr.BASE);ids=sorted(range(len(sc)),key=lambda i:sc[i],reverse=True)[:3];old=[i for i in ids if sc[i]>tr.BASE_CUT];slots=max(0,3-len(old));base=[x for x in tracks[:3] if x['score']>freeze['old_track_threshold']][:slots];basehit=any(coverage(pool[i],truth,False)[0]>=3 for i in old) or any(coverage(x,truth,True)[0]>=3 for x in base);used={id(x) for x in base};remaining=max(0,slots-len(base));
      regular=sorted((x for x in tracks if id(x) not in used and sweep_score(x)>freeze['threshold']),key=sweep_score,reverse=True)[:remaining]; gated=sorted((x for x in tracks if id(x) not in used and sweep_gate_score(x)>freeze['threshold']),key=sweep_score,reverse=True)[:remaining];
      def hits(cs):return [coverage(x,truth,True) for x in cs if coverage(x,truth,True)[0]>=3]
      rh=hits(regular);gh=hits(gated);rows.append({'source':item['id'],'offset':off,'condition':cond,'speed':speed,'direction':direction,'snr_db':truth['snr_db'],'baseline_hit':basehit,'ungated_hit':bool(basehit or rh),'gated_hit':bool(basehit or gh),'ungated_added_coverage':[v[1] for v in rh],'gated_added_coverage':[v[1] for v in gh]})
  print('SITE_DONE',item['id'],flush=True)
 summary={}
 for speed in SPEEDS:
  for direction in DIRECTIONS:
   v=[x for x in rows if x['speed']==speed and x['direction']==direction];assert len(v)==63
   summary[f'{speed:.3f}_{direction:+d}']={'cases':len(v),'baseline_hits':sum(x['baseline_hit'] for x in v),'ungated_hits':sum(x['ungated_hit'] for x in v),'gated_hits':sum(x['gated_hit'] for x in v),'gated_misses':sum(not x['gated_hit'] for x in v),'gate_lost_vs_ungated':sum(x['ungated_hit'] and not x['gated_hit'] for x in v),'gate_recovered_vs_ungated':sum(x['gated_hit'] and not x['ungated_hit'] for x in v)}
 result={'note':'Development dataset already inspected when setting gate. Paired synthetic 0.9s chirps at -25dB, center frequency clipped 1050..3900 Hz, both directions, 3 windows x 3 channel conditions per 7 recordings; matching >=3 points within 60Hz. Slow chirps can coincidentally match constant-frequency detections: consider coverage. Background counts once, from prior same-waveform evaluation, not multiplied by speed.','summary':summary,'background_original_channel':bgdev['results']['original']['summary'],'background_gate':bgdev['results']['min_abs_slope_500_hz_s']['summary'],'rows':rows};OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(summary),flush=True)
if __name__=='__main__':main()
