"""Calibrate accumulator on training backgrounds; compare on used development sites."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'experiments'),str(ROOT/'backend')]
import isd_weak_train_validation as tr,stereo_locator_adaptive as det
from generate_ihta_low_alert_cases import audio_from_file
import sweep_path_accumulator as acc
ART=ROOT/'experiments/adaptive_study';TRAIN=ROOT/'experiments/datasets/isd_expansion';OUT=ART/'weak_path_accumulator_calibration.json'
if OUT.exists():raise FileExistsError(OUT)
values=[]
for item in json.loads((TRAIN/'manifest.json').read_text(encoding='utf8'))['files']:
 if item['split']!='train':continue
 p=TRAIN/item['file'];digest=hashlib.sha256(p.read_bytes()).hexdigest();assert digest==item['sha256'];audio=audio_from_file(p)
 for off in (0,9,18):
  clip=audio[off*tr.RATE:(off+8)*tr.RATE];rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f'isd-stage1-v1:{digest}:{off}'.encode()).digest()[:8],'big'));freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));ch=int(rng.integers(0,2))
  for cond in tr.COND:
   _,bg,_=tr.build(clip,digest,off,'tone',cond,freq,start,ch);wave,_=det.read_audio(bg);values.append(max((x['score'] for x in acc.tracks(wave)),default=0.))
 print('TRAIN',item['file'],flush=True)
assert len(values)==144
OUT.write_text(json.dumps({'threshold':max(values),'training_background_cases':144,'scores':values,'accumulator_sha256':hashlib.sha256((ROOT/'experiments/sweep_path_accumulator.py').read_bytes()).hexdigest()},indent=2)+'\n',encoding='utf8');print('CUT',max(values),flush=True)
