"""Frozen trajectory grouping experiment, packaged without research datasets."""
from pathlib import Path
import json,hashlib
import numpy as np
from scipy.special import expit
import stereo_locator_adaptive as detector
import stereo_adaptive_ranker as adaptive_ranker
import stereo_track_ridges as ridges
import stereo_track_group as grouping
import stereo_track_150 as candidate150
import stereo_track_35 as candidate35

MODEL_PATH=Path(__file__).with_name('stereo_track_models.json')
MODEL_SHA256='71a59979ea0414a06c434cce442cac23e6fe4bb58bed9e738319ddc9529e39b3'
VERSION='track-event-group-v1'
PAIR_VERSION='track-pair-refine-v2'
CUT={'slow':3.6279054076382913,'fast':2.4082469928549255}

def _models():
    raw=MODEL_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=MODEL_SHA256:raise ValueError('轨迹实验模型校验失败')
    return json.loads(raw)

def _sweep(c):
    t=np.asarray(c['times'],float);f=np.asarray(c['frequencies'],float)
    if len(t)<5 or t[-1]<=t[0]:return None,0.
    slope,intercept=np.polyfit(t-t[0],f,1);movement=float(np.abs(np.diff(f)).sum())
    direction=abs(float(f[-1]-f[0]))/movement if movement else 0.
    residual=float(np.median(np.abs(f-(slope*(t-t[0])+intercept))))
    if abs(slope)<100:return None,0.
    base=float(c['score']*direction/(1+residual/50.))
    return ('fast',base*min(abs(slope)/500.,1.)) if abs(slope)>=500 else ('slow',base)

def _guard_logit(model,c):
    t=np.asarray(c['times']);f=np.asarray(c['frequencies']);slope,intercept=np.polyfit(t-t[0],f,1)
    dist=float(np.abs(np.diff(f)).sum());res=float(np.median(abs(f-(slope*(t-t[0])+intercept))))
    values=np.array([np.log1p(c['score']),np.log1p(len(t)*256/22050),np.log1p(abs(slope)),
        abs(f[-1]-f[0])/dist if dist else 0.,np.log1p(res),c['mean_prominence_db'],c['mean_channel_difference']])
    return float(np.r_[1.,(values-np.asarray(model['mean']))/np.asarray(model['scale'])]@np.asarray(model['weights']))

def guard(raw,models):
    wave,_=detector.read_audio(raw);tracks=ridges.tracks(wave)
    ls=detector.candidate_lists(raw,profile='sensitive',limit=24)
    pool=detector.pool(ls['original'],ls['adjusted'],max_candidates=48)
    scores=adaptive_ranker.scores(pool,models['base'])
    old=[pool[i] for i in sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3] if scores[i]>models['base']['threshold']]
    initial=[c for c in tracks[:3] if c['score']>models['old_track_threshold']][:3-len(old)]
    used={id(c) for c in initial};extra=[]
    for c in tracks:
        if id(c) in used:continue
        branch,value=_sweep(c)
        if branch and value>CUT[branch] and _guard_logit(models['guard_model'],c)>models['guard_threshold']:
            extra.append((value/CUT[branch],c))
    extra.sort(key=lambda x:x[0],reverse=True)
    existing=[('old',c) for c in old]+[('track',c) for c in initial]
    if len(existing)==3 and extra and existing[-1][0]=='old':return existing[:2]+[('sweep',extra[0][1])]
    return existing+[('sweep',c) for _,c in extra[:max(0,3-len(existing))]]

class Ranker:
    def __init__(self,data):self.data=data
    def predict_proba(self,X):
        m=self.data;p=expit(((np.asarray(X)-m['mean'])/m['scale'])@np.asarray(m['coef'])+m['intercept'])
        return np.column_stack((1-p,p))

def _render(event):
    c=event['representative'];freq=c.get('frequency_hz')
    if freq is None:freq=float(np.median(np.asarray(c['frequencies'])))
    return {'start':float(c['start']),'end':float(c['end']),'channel':c['channel'],
        'frequency_hz':round(float(freq),1),'prominence_db':round(float(c.get('mean_prominence_db',c.get('prominence_db',0))),1),
        'channel_difference':float(c.get('mean_channel_difference',c.get('channel_difference',0))),
        'support_frames':int(c.get('support_frames',0)), 'score':float(c.get('unified_score',c.get('score',0))),
        'source':'track_group','kind':event['guard_kind'] or 'candidate',
        'member_count':len(event['members']),'guard_preserved':event['guard_kind'] is not None,
        'has_signal_features':'mean_prominence_db' in c or 'prominence_db' in c,
        'is_old_guard': bool(event['guard_kind']=='old' and event.get('representative_is_guard')),
        **({'track':{'times':[float(v) for v in c['times']], 'frequencies':[float(v) for v in c['frequencies']]}}
           if 'times' in c and 'frequencies' in c and len(c['times'])==len(c['frequencies']) else {}),
        **({'dechirp_pair':True} if c.get('dechirp_pair') else {})}

def locate(raw,mode='auto_track_group'):
    if mode not in ('auto_track_group','auto_track_35','auto_track_pair'):raise ValueError('未知轨迹模式')
    models=_models();mod=candidate35 if mode=='auto_track_35' else candidate150
    wave,rate=detector.read_audio(raw)
    if rate!=22050 or len(wave)/rate<8:raise ValueError('轨迹定位需要 8 秒双声道录音')
    base=guard(raw,models);f,t,z=mod.w.spectrum(wave);evidence=mod.w.whiten(z)
    old=mod.fine_candidates(f,t,evidence);broad=mod.expanded_candidates(f,t,evidence)
    for c in old+broad:c['evidence']=mod.evidence(c,evidence,z)
    pool=grouping.merge_candidates(old,broad,Ranker(models['ranker']))
    events=grouping.group_events(base,pool,models['ranker']['threshold'])
    if mode=='auto_track_pair':
        from stereo_track_pair import refine_events
        from stereo_track_flat import suppress
        events=refine_events(wave,rate,suppress(events))
    return {'version':(PAIR_VERSION if mode=='auto_track_pair' else VERSION+'-'+('35' if mode=='auto_track_35' else '150')),'duration':len(wave)/rate,
        'candidates':[_render(x) for x in events], 'experimental':True,
        'candidate_frequency_hz':35 if mode=='auto_track_35' else 150,
        'model_sha256':MODEL_SHA256,'limitations':('双峰是频域候选，不一定代表两个独立声源；仅在已有轨迹且有空位时细化。' if mode=='auto_track_pair' else '研究实验模式；轨迹相近不一定是同一声源，35 Hz 方案尚未证明优于原算法。')}
