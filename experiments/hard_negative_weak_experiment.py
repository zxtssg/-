"""Hard-negative mining v1, training-only mine and validation-only threshold; exploratory sources."""
from pathlib import Path
import json
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
import train_adaptive_ranker as t
import stereo_adaptive_ranker as r
from evaluate_real_stereo import hit
ROOT=Path(__file__).resolve().parents[1]; ART=ROOT/'experiments/adaptive_study'

def fit_hard(train, seed):
    xs=[]; ys=[]; weak=[]; groups=[]
    for row in train:
        for c in t.candidate_pool(row):
            xs.append(r.features(c)); ys.append(int(row['truth'] is not None and hit(c,row['truth'])))
            weak.append(row['kind']=='weak'); groups.append(c)
    x=np.stack(xs); y=np.asarray(ys); weak=np.asarray(weak)
    score=np.asarray(r.scores(groups,seed))
    neg=score[y==0]; cut=float(np.quantile(neg,.85))
    hard=(y==0)&(score>=cut)
    w=np.ones(len(y)); w[(y==1)&weak]=2.; w[hard]=3.
    for label in (0,1): w[y==label]*=.5/w[y==label].sum()
    mean=x.mean(0); scale=x.std(0); scale[scale<1e-8]=1.; z=(x-mean)/scale
    def objective(v):
        logits=z@v[:-1]+v[-1]; residual=w*(expit(logits)-y)
        value=np.sum(w*(np.logaddexp(0,logits)-y*logits))+.0001*np.dot(v[:-1],v[:-1])
        return value,np.r_[z.T@residual+.0002*v[:-1],residual.sum()]
    result=minimize(objective,np.zeros(z.shape[1]+1),jac=True,method='L-BFGS-B',options={'maxiter':600,'ftol':1e-11})
    if not result.success: raise RuntimeError(result.message)
    model={'version':r.VERSION,'features':list(r.FEATURES),'mean':mean.tolist(),'scale':scale.tolist(),'weights':result.x[:-1].tolist(),'bias':float(result.x[-1]),'mined_training_negative_score_quantile':.85,'hard_negative_weight':3.,'weak_positive_weight':2.}
    return model,{'candidate_count':len(y),'positive_count':int(y.sum()),'mined_hard_negatives':int(hard.sum()),'training_score_cutoff':cut}

def predict(rows,model): return [(row,r.rank(t.candidate_pool(row),model)) for row in rows]
def metrics(pred,cutoff):
    out={}
    for cond in t.CONDITIONS:
        group=[(a,b) for a,b in pred if a['condition']==cond]; bg=[(a,b) for a,b in group if a['truth'] is None]
        out[cond]={'background':sum(any(c['model_score']>cutoff for c in b) for a,b in bg),'background_cases':len(bg)}
        for kind in ('weak','medium','strong'):
            p=[(a,b) for a,b in group if a['kind']==kind]
            out[cond][kind]=sum(any(c['model_score']>cutoff and hit(c,a['truth']) for c in b) for a,b in p);out[cond][kind+'_cases']=len(p)
    return out
def main():
    train,tn,th,_,_=t.load_split('train'); val,vn,vh,_,_=t.load_split('validation'); assert not th&vh
    old=json.loads((ART/'model.json').read_text(encoding='utf8')); model,diag=fit_hard(train,old)
    baseval=predict(val,old); baseline=metrics(baseval,old['threshold']); budget={k:baseline[k]['background'] for k in t.CONDITIONS}
    valpred=predict(val,model); scores=sorted({c['model_score'] for a,b in valpred if a['truth'] is None for c in b})
    cut=old['threshold']
    # Pick highest weak hits within baseline alert budget; tie-break total positive hits then higher cutoff.
    trials=[]
    for q in scores+[1.0]:
        m=metrics(valpred,q)
        if all(m[k]['background']<=budget[k] for k in t.CONDITIONS):
            trials.append((sum(m[k]['weak'] for k in t.CONDITIONS),sum(m[k][z] for k in t.CONDITIONS for z in ('weak','medium','strong')),q,m))
    _,_,cut,vm=max(trials)
    paths=sorted((t.cases.CASES/'holdout').glob('*.json')); test=[]; seen=set()
    for p in paths:
        d=json.loads(p.read_text(encoding='utf8')); assert d['source_sha256'] not in th|vh|seen;seen.add(d['source_sha256']);test.extend(d['cases'])
    assert len(paths)==18
    report={'caveat':'探索性：此前用过的18条录音，不是盲测；阈值只在开发验证集选择。','method':'以现有模型在训练集内给负候选打分，训练负候选前15%按分数挖掘并加权；弱正例权重2；不使用验证/测试标签训练。','train_sources':len(tn),'validation_sources':len(vn),'exploratory_evaluation_sources':len(paths),'hard_negative_training':diag,'background_alert_budget':budget,'A_baseline':{'threshold':old['threshold'],'validation':baseline,'evaluation':metrics(predict(test,old),old['threshold'])},'D_hard_negative':{'threshold':cut,'validation':vm,'evaluation':metrics(predict(test,model),cut)},'model':model}
    out=ART/'hard_negative_exploratory.json'
    if out.exists(): raise FileExistsError(out)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('MINE',diag,'budget',budget,'D_threshold',cut)
    for name in ('A_baseline','D_hard_negative'): print(name,json.dumps(report[name],ensure_ascii=False))
if __name__=='__main__': main()
