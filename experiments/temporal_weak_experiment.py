"""Temporal features on corrected synthetic chirp; exploratory group-separated study."""
from pathlib import Path
import hashlib, io, json, wave
import numpy as np
from scipy import signal
from scipy.optimize import minimize
from scipy.special import expit
import morphology_weak_stress as m
import stereo_locator_adaptive as det, stereo_adaptive_ranker as r
from generate_ihta_low_alert_cases import audio_from_file
ROOT=Path(__file__).resolve().parents[1]; ART=ROOT/'experiments/adaptive_study'; RATE=m.RATE

def target(x,source,offset,shape,cond,freq,start,channel):
    # Old chirp formula divided its phase by duration twice. Correct f(t)=f0+(f1-f0)t/duration.
    if shape!='chirp': return m.make_raw(x,source,offset,shape,cond,freq,start,channel)
    n=len(x); t=np.arange(n)/RATE; dur=.9; local=np.clip(t-start,0,dur); f0=max(250.,freq-600);f1=min(4800.,freq+600)
    env=np.clip(np.minimum((t-start)/.06,(start+dur-t)/.06),0,1)
    template=env*np.sin(2*np.pi*(f0*local+.5*(f1-f0)*local**2/dur))
    a=int(start*RATE);b=int((start+dur)*RATE); nr=np.sqrt(np.mean(x[a:b,channel]**2));sr=np.sqrt(np.mean(template[a:b]**2));
    if min(nr,sr)<1e-9:raise ValueError('invalid background')
    z=x.copy();z[:,channel]+=nr*10**(-25/20)/sr*template;scale=.95/max(np.max(np.abs(z)),np.max(np.abs(x)));g=np.ones(2)
    if cond=='left_055':g[0]=.55
    if cond=='right_055':g[1]=.55
    pcm=(np.clip(z*scale*g,-.98,.98)*32767).astype('<i2');buf=io.BytesIO()
    with wave.open(buf,'wb') as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(RATE);w.writeframes(pcm.tobytes())
    return buf.getvalue(),{'start':start,'end':start+dur,'frequency_hz':freq,'frequency_min_hz':f0,'frequency_max_hz':f1,'channel':('left','right')[channel]}

def match(c,t,shape):
    if shape!='chirp':return m.target_hit(c,t,shape)
    if c['channel']!=t['channel'] or c['end']<t['start'] or c['start']>t['end']:return False
    # Candidate peak must match instantaneous target frequency at some overlap time.
    a=max(c['start'],t['start']);b=min(c['end'],t['end']);dur=t['end']-t['start'];
    f=lambda v:t['frequency_min_hz']+(t['frequency_max_hz']-t['frequency_min_hz'])*(v-t['start'])/dur
    return f(a)-60<=c['frequency_hz']<=f(b)+60

def temporal(audio,c):
    # Relative envelope variability and frequency trajectory slope/coherence in the candidate time/frequency neighbourhood.
    ch=0 if c['channel']=='left' else 1
    lo=max(0,int((c['start']-.12)*RATE));hi=min(len(audio),int((c['end']+.12)*RATE)); x=audio[lo:hi,ch]
    if len(x)<512:return [0.,0.,0.]
    ff,tt,zz=signal.stft(x,RATE,nperseg=512,noverlap=384,boundary=None); mag=np.abs(zz)
    band=(ff>=max(150,c['frequency_hz']-350))&(ff<=min(5000,c['frequency_hz']+350))
    if not band.any() or mag.shape[1]<3:return [0.,0.,0.]
    q=mag[band];e=np.sqrt(np.mean(q*q,axis=0)); envvar=float(np.std(e)/(np.mean(e)+1e-9)); peaks=ff[band][np.argmax(q,axis=0)]
    if np.std(peaks)<1e-9:return [min(envvar,5),0.,0.]
    slope=float(np.polyfit(tt,peaks,1)[0]);corr=float(np.corrcoef(tt,peaks)[0,1]);return [min(envvar,5),float(np.clip(slope/2000,-3,3)),abs(corr) if np.isfinite(corr) else 0.]

def generate():
    mani=json.loads((m.DATA/'manifest.json').read_text(encoding='utf8')); rows=[];sources=[]
    for idx,item in enumerate(mani['files']):
        p=m.DATA/item['file']; sha=hashlib.sha256(p.read_bytes()).hexdigest();assert sha==item['sha256']
        split='train' if idx<10 else ('validation' if idx<14 else 'evaluation');sources.append({'id':item['id'],'sha256':sha,'split':split}); audio=audio_from_file(p)
        for offset in (0,9,18):
            x=audio[offset*RATE:(offset+8)*RATE]; assert len(x)==8*RATE
            rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f"morph-v1:{item['id']}:{offset}".encode()).digest()[:8],'big')); freq=float(rng.uniform(450,3900));start=float(rng.uniform(2,5.7));chan=int(rng.integers(0,2))
            for cond in m.CONDITIONS:
                for shape in (*m.SHAPES,'background'):
                    if shape=='background':
                        scale=.95/max(float(np.max(np.abs(x))),1e-12);g=np.ones(2)
                        if cond=='left_055':g[0]=.55
                        if cond=='right_055':g[1]=.55
                        pcm=(np.clip(x*scale*g,-.98,.98)*32767).astype('<i2');b=io.BytesIO()
                        with wave.open(b,'wb') as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(RATE);w.writeframes(pcm.tobytes())
                        raw=b.getvalue();truth=None
                    else:raw,truth=target(x,item['id'],offset,shape,cond,freq,start,chan)
                    lists=det.candidate_lists(raw,profile='sensitive',limit=24);pool=det.pool(lists['original'],lists['adjusted'],max_candidates=48);sig,_=det.read_audio(raw)
                    feats=[np.r_[r.features(c),temporal(sig,c)].tolist() for c in pool]
                    labels=[int(truth is not None and match(c,truth,shape)) for c in pool]
                    rows.append({'source':item['id'],'split':split,'offset':offset,'condition':cond,'shape':shape,'features':feats,'labels':labels,'old_scores':r.scores(pool,json.loads((ART/'model.json').read_text(encoding='utf8')))})
        print('SOURCE_COMPLETE',idx+1,item['id'],split,flush=True)
    return sources,rows

def fit(rows):
    xx=[]; yy=[]; ww=[]
    for row in rows:
        if row['split']!='train':continue
        for v,y in zip(row['features'],row['labels']):xx.append(v);yy.append(y);ww.append(2 if y and row['shape'] in ('pulse_train','chirp') else 1)
    x=np.array(xx); y=np.array(yy);w=np.array(ww,dtype=float);mean=x.mean(0);scale=x.std(0);scale[scale<1e-8]=1;z=(x-mean)/scale
    for k in (0,1):w[y==k]*=.5/w[y==k].sum()
    def fun(v):
        a=z@v[:-1]+v[-1];d=w*(expit(a)-y);return np.sum(w*(np.logaddexp(0,a)-y*a))+.00005*np.dot(v[:-1],v[:-1]),np.r_[z.T@d+.0001*v[:-1],d.sum()]
    opt=minimize(fun,np.zeros(x.shape[1]+1),jac=True,method='L-BFGS-B',options={'maxiter':1000,'ftol':1e-10})
    if not opt.success:raise RuntimeError(opt.message)
    return {'mean':mean.tolist(),'scale':scale.tolist(),'weights':opt.x[:-1].tolist(),'bias':float(opt.x[-1]),'training_samples':len(y),'positive_candidates':int(y.sum())}

def scores(row,model):
    if not row['features']:return []
    x=np.array(row['features']);return expit(((x-np.array(model['mean']))/np.array(model['scale']))@np.array(model['weights'])+model['bias']).tolist()
def evaluate(rows,model,cut):
    o={}
    for cond in m.CONDITIONS:
        o[cond]={}
        for shape in (*m.SHAPES,'background'):
            rr=[r for r in rows if r['condition']==cond and r['shape']==shape]; found=0; pool=0; ranked=0;alerts=0
            for row in rr:
                s=row['old_scores'] if model is None else scores(row,model); ix=sorted(range(len(s)),key=lambda i:s[i],reverse=True)[:3];above=[i for i in ix if s[i]>cut]
                alerts+=bool(above);pool+=any(row['labels']);ranked+=any(row['labels'][i] for i in ix);found+=any(row['labels'][i] for i in above)
            o[cond][shape]={'cases':len(rr),'pool':pool,'top3':ranked,'hits':found,'alerts':alerts}
    return o

def main():
    sources,rows=generate();model=fit(rows);val=[x for x in rows if x['split']=='validation'];test=[x for x in rows if x['split']=='evaluation'];base=json.loads((ART/'model.json').read_text(encoding='utf8'));cut0=base['threshold'];bv=evaluate(val,None,cut0);budget={c:bv[c]['background']['alerts'] for c in m.CONDITIONS}
    vals=sorted({s for row in val if row['shape']=='background' for s in scores(row,model)})+[1.];trials=[]
    for cut in vals:
        e=evaluate(val,model,cut)
        if all(e[c]['background']['alerts']<=budget[c] for c in m.CONDITIONS):
            hits=sum(e[c][sh]['hits'] for c in m.CONDITIONS for sh in m.SHAPES);trials.append((hits,cut,e))
    _,cut,ev=max(trials,key=lambda x:x[:2]);before=evaluate(test,None,cut0);after=evaluate(test,model,cut)
    report={'note':'探索性：源录音以前看过，不是外部盲测；10/4/4录音来源分组，切片不跨组。修正旧扫频公式的时长除法错误并使用时间一致的扫频命中匹配。目标均合成-25dB，未检验PCM16后SNR。','sources':sources,'candidate_features':'原8项+局部能量变化系数、频率轨迹斜率和相关度','validation_background_budget':budget,'threshold':cut,'model':model,'validation':ev,'evaluation_baseline':before,'evaluation_temporal':after,'cases':rows}
    path=ART/'temporal_weak_exploratory.json'
    if path.exists():raise FileExistsError(path)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('RESULT threshold',cut,'budget',budget)
    for c in m.CONDITIONS:
        for sh in (*m.SHAPES,'background'):print(c,sh,'A',before[c][sh],'B',after[c][sh])
if __name__=='__main__':main()
