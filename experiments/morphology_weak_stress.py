"""Morphology stress test: frozen tone-trained ranker on new synthetic event shapes."""
from pathlib import Path
import hashlib, io, json, sys, wave
import numpy as np
from scipy.signal import chirp as linear_chirp
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'));sys.path.insert(0,str(ROOT/'experiments'))
import stereo_locator_adaptive as det, stereo_adaptive_ranker as ranker
from generate_ihta_low_alert_cases import audio_from_file
from train_adaptive_ranker import candidate_pool
from evaluate_real_stereo import hit as tone_hit
ART=ROOT/'experiments/adaptive_study'; DATA=ROOT/'experiments/datasets/urban_world_adaptive_test'
RATE=22050; CONDITIONS=('none','left_055','right_055'); SHAPES=('tone','pulse_train','chirp')

def make_raw(x, source, offset, shape, condition, freq, start, channel):
    n=len(x); t=np.arange(n)/RATE; dur=.9; end=start+dur
    env=np.clip(np.minimum((t-start)/.06,(end-t)/.06),0,1)
    phase=2*np.pi*freq*t
    if shape=='tone': template=env*np.sin(phase); truth={'start':start,'end':end,'frequency_hz':freq,'channel':('left','right')[channel]}
    elif shape=='pulse_train':
        local=t-start; pulse=((local>=0)&(local<dur))
        gate=np.zeros(n)
        for k in range(6):
            a=start+k*.14; b=a+.075
            gate=np.maximum(gate,np.clip(np.minimum((t-a)/.008,(b-t)/.008),0,1))
        template=gate*np.sin(phase); truth={'start':start,'end':end,'frequency_hz':freq,'channel':('left','right')[channel]}
    else:
        local=np.clip((t-start)/dur,0,1); f0=max(250.,freq-600); f1=min(4800.,freq+600)
        template=env*np.sin(2*np.pi*(f0*local*dur+.5*(f1-f0)*(local*local)*dur)/dur)
        truth={'start':start,'end':end,'frequency_hz':freq,'frequency_min_hz':f0,'frequency_max_hz':f1,'channel':('left','right')[channel]}
    first=max(0,int(start*RATE)); last=min(n,int(end*RATE)); noise=np.sqrt(np.mean(x[first:last,channel]**2)); sr=np.sqrt(np.mean(template[first:last]**2))
    if noise<1e-9 or sr<1e-9: raise ValueError('invalid calibration background')
    amplitude=noise*10**(-25/20)/sr
    z=x.copy(); z[:,channel]+=amplitude*template
    scale=.95/max(float(np.max(np.abs(x))),float(np.max(np.abs(z))),1e-12)
    gains=np.ones(2)
    if condition=='left_055': gains[0]=.55
    if condition=='right_055': gains[1]=.55
    pcm=(np.clip(z*scale*gains,-.98,.98)*32767).astype('<i2')
    out=io.BytesIO()
    with wave.open(out,'wb') as w: w.setnchannels(2);w.setsampwidth(2);w.setframerate(RATE);w.writeframes(pcm.tobytes())
    return out.getvalue(),truth

def target_hit(c,t,shape):
    if c['channel']!=t['channel'] or c['end']<t['start'] or c['start']>t['end']: return False
    f=c['frequency_hz']
    if shape=='chirp': return t['frequency_min_hz']-45<=f<=t['frequency_max_hz']+45
    return abs(f-t['frequency_hz'])<=45

def evaluate():
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf8')); model=json.loads((ART/'model.json').read_text(encoding='utf8')); cutoff=float(model['threshold'])
    allrows=[]; sources=[]
    for item in manifest['files']:
        p=DATA/item['file']; actual=hashlib.sha256(p.read_bytes()).hexdigest()
        if actual!=item['sha256']: raise ValueError('audio hash mismatch '+p.name)
        audio=audio_from_file(p); sources.append({'id':item['id'],'city':item['city'],'sha256':actual})
        for offset in (0,9,18):
            x=audio[offset*RATE:(offset+8)*RATE]
            if len(x)!=8*RATE: raise ValueError('short clip '+p.name)
            seed=int.from_bytes(hashlib.sha256(f"morph-v1:{item['id']}:{offset}".encode()).digest()[:8],'big'); rng=np.random.default_rng(seed)
            freq=float(rng.uniform(450,3900));start=float(rng.uniform(2.,5.7));channel=int(rng.integers(0,2))
            for condition in CONDITIONS:
                for shape in SHAPES:
                    raw,truth=make_raw(x,item['id'],offset,shape,condition,freq,start,channel)
                    lists=det.candidate_lists(raw,profile='sensitive',limit=24); pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48)
                    ranked=ranker.rank(pool,model); oracle=any(target_hit(c,truth,shape) for c in pool)
                    top3=any(target_hit(c,truth,shape) for c in ranked); alerted=[c for c in ranked if c['model_score']>cutoff]
                    final=any(target_hit(c,truth,shape) for c in alerted)
                    allrows.append({'source':item['id'],'city':item['city'],'offset_s':offset,'condition':condition,'shape':shape,'pool_size':len(pool),'pool_oracle':oracle,'top3_hit':top3,'final_hit':final,'background_alert':None,'truth':truth})
                # No-injection background once for each condition/clip.
                scale=.95/max(float(np.max(np.abs(x))),1e-12); gains=np.ones(2)
                if condition=='left_055': gains[0]=.55
                if condition=='right_055': gains[1]=.55
                pcm=(np.clip(x*scale*gains,-.98,.98)*32767).astype('<i2');out=io.BytesIO()
                with wave.open(out,'wb') as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(RATE);w.writeframes(pcm.tobytes())
                ls=det.candidate_lists(out.getvalue(),profile='sensitive',limit=24); pp=det.pool(ls['original'],ls['adjusted'],max_candidates=48); rr=ranker.rank(pp,model)
                allrows.append({'source':item['id'],'city':item['city'],'offset_s':offset,'condition':condition,'shape':'background','pool_size':len(pp),'pool_oracle':None,'top3_hit':None,'final_hit':None,'background_alert':any(c['model_score']>cutoff for c in rr),'truth':None})
    summary={}
    for cond in CONDITIONS:
        summary[cond]={}
        for shape in (*SHAPES,'background'):
            g=[r for r in allrows if r['condition']==cond and r['shape']==shape]
            if shape=='background': summary[cond][shape]={'cases':len(g),'alerts':sum(x['background_alert'] for x in g)}
            else: summary[cond][shape]={'cases':len(g),'pool_hits':sum(x['pool_oracle'] for x in g),'top3_hits':sum(x['top3_hit'] for x in g),'threshold_hits':sum(x['final_hit'] for x in g),'pool_misses':sum(not x['pool_oracle'] for x in g),'rank_or_threshold_misses':sum(x['pool_oracle'] and not x['final_hit'] for x in g)}
    report={'note':'形态压力测试；18条来源音频此前已用于实验，合成目标形态是新增开发条件，不是独立盲测。每段录音派生多个相关案例。阈值/模型完全冻结，沿用纯音实验模型与门槛。弱目标为-25 dB SNR；chirp按频率范围匹配。','method':'固定tone训练的ranker和threshold；自适应候选池48上限；分析tone、6脉冲窄带音、线性扫频；每个条件每段8秒无注入背景作提醒计数。','source_count':len(sources),'source_hashes':sources,'clip_offsets':[0,9,18],'cases':len(allrows),'synthetic_snr_db':-25,'threshold':cutoff,'summary':summary,'cases_detail':allrows}
    out=ART/'morphology_weak_stress.json'
    if out.exists():raise FileExistsError(out)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('MORPH_CASES',len(allrows),'sources',len(sources),'frozen_threshold',cutoff)
    for cond,val in summary.items():print(cond,json.dumps(val,ensure_ascii=False))
if __name__=='__main__':evaluate()
