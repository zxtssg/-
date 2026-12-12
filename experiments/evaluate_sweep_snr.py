"""Fixed-parameter, paired SNR study on previously used development recordings."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,isd_weak_stage1_diagnosis as diag,diagnose_track_hits_and_background as helper
from evaluate_sweep_speeds import SPEEDS,DIRECTIONS
from evaluate_sweep_two_branch import strict
from evaluate_sweep_second_stage import setup,predict
ART=ROOT/'experiments/adaptive_study';DATA=ROOT/'experiments/datasets/urban_world_sweep_holdout';OUT=ART/'sweep_snr_comparison.json';SNRS=(-15.,-20.)

def generate(x,condition,freq,start,channel,speed,direction,snr_db):
 duration=.9;end=start+duration;center=float(np.clip(freq,1050.,3900.));f0=center-direction*speed*duration/2;f1=center+direction*speed*duration/2;t=np.arange(len(x))/tr.RATE;local=np.clip(t-start,0,duration);envelope=np.clip(np.minimum((t-start)/.06,(end-t)/.06),0,1);template=envelope*np.sin(2*np.pi*(f0*local+.5*direction*speed*local**2));a=int(start*tr.RATE);b=int(end*tr.RATE);noise=np.sqrt(np.mean(x[a:b,channel]**2));strength=np.sqrt(np.mean(template[a:b]**2));assert min(noise,strength)>1e-9
 y=x.copy();y[:,channel]+=noise*10**(snr_db/20)/strength*template;scale=.95/max(float(np.max(abs(x))),float(np.max(abs(y))),1e-12);gain=np.ones(2)
 if condition=='left_055':gain[0]=.55
 elif condition=='right_055':gain[1]=.55
 bg=(np.clip(x*scale*gain,-.98,.98)*32767).astype('<i2');sig=(np.clip(y*scale*gain,-.98,.98)*32767).astype('<i2');measured=20*np.log10((np.sqrt(np.mean((sig[a:b,channel].astype(float)-bg[a:b,channel].astype(float))**2))+1e-12)/(np.sqrt(np.mean(bg[a:b,channel].astype(float)**2))+1e-12));assert abs(measured-snr_db)<1
 return diag.wav_bytes(sig),{'start':start,'end':end,'frequency_start_hz':f0,'frequency_end_hz':f1,'channel':('left','right')[channel],'snr_db':float(measured)}

def main():
 if OUT.exists():raise FileExistsError(OUT)
 freeze=json.loads((ART/'sweep_independent_freeze.json').read_text(encoding='utf8'));prior=json.loads((ART/'sweep_second_stage_comparison.json').read_text(encoding='utf8'));manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8'));model=prior['model'];threshold=prior['threshold_logit'];helper.DATA=DATA
 for p,h in freeze['hashes'].items():assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h
 rows=[]
 for r in prior['rows']:
  if r['shape']=='chirp':rows.append({'source':r['source'],'offset':r['offset'],'condition':r['condition'],'speed':r['speed'],'direction':r['direction'],'target_snr':-25.,'first_hit':r['first_hit'],'second_hit':r['second_hit']})
 for item in manifest['files']:
  for off in (0,9,18):
   clip,digest,freq,start,ch=helper.get_case(item,off)
   for cond in tr.COND:
    for speed in SPEEDS:
     for direction in DIRECTIONS:
      for snr in SNRS:
       raw,truth=generate(clip,cond,freq,start,ch,speed,direction,snr);_,base,candidates,ba,slots=setup(raw,freeze);first=[c for _,c in candidates[:slots]];second=[c for _,c in candidates if predict(model,c)>threshold][:slots];basehit=any(strict(c,truth) for c in base);rows.append({'source':item['id'],'offset':off,'condition':cond,'speed':speed,'direction':direction,'target_snr':snr,'measured_snr':truth['snr_db'],'first_hit':bool(basehit or any(strict(c,truth) for c in first)),'second_hit':bool(basehit or any(strict(c,truth) for c in second))})
  print('SITE_DONE',item['id'],flush=True)
 summary={}
 for snr in (-25.,-20.,-15.):
  group=[x for x in rows if x['target_snr']==snr];assert len(group)==504
  per={}
  for speed in SPEEDS:
   v=[x for x in group if x['speed']==speed];assert len(v)==126
   per[f'{speed:.3f}']={'cases':len(v),'first_hits':sum(x['first_hit'] for x in v),'second_hits':sum(x['second_hit'] for x in v),'up_hits':sum(x['second_hit'] for x in v if x['direction']==1),'down_hits':sum(x['second_hit'] for x in v if x['direction']==-1)}
  summary[str(snr)]={'cases':len(group),'first_hits':sum(x['first_hit'] for x in group),'second_hits':sum(x['second_hit'] for x in group),'per_speed':per}
 out={'note':'Previously inspected development recordings, not independent. Same seven recordings, windows, channel conditions, target speed/direction/start and center across SNRs; each 0.9s synthetic target, strict spectral track hit. -25 dB rows reused unchanged from prior second-stage experiment; -20 and -15 newly generated. Report separately by speed, non-independent correlated repeated conditions; model and thresholds fixed. Background counts from prior same dataset; not multiplied across SNR. SNR measured within target channel/window before amplitude scaling and verified post PCM.', 'prior_sha256':hashlib.sha256((ART/'sweep_second_stage_comparison.json').read_bytes()).hexdigest(),'summary':summary,'background':prior['background'],'rows':rows};OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SUMMARY',json.dumps(summary),'BACKGROUND',json.dumps(prior['background']),flush=True)
if __name__=='__main__':main()
