"""Exploratory A/B/C comparison; previously examined recordings are NOT blind test."""
import json
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
import train_adaptive_ranker as t
import stereo_adaptive_ranker as r
from evaluate_real_stereo import hit
ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/'experiments/adaptive_study'

def fit(rows):
    xx=[]; yy=[]; weights=[]
    for row in rows:
        for c in t.candidate_pool(row):
            y=int(row['truth'] is not None and hit(c,row['truth']))
            xx.append(r.features(c)); yy.append(y)
            weights.append(4. if y and row['kind']=='weak' else (2. if not y and row['truth'] is None else 1.))
    x=np.stack(xx); y=np.array(yy); w=np.array(weights)
    mean=x.mean(0); scale=x.std(0); scale[scale<1e-8]=1; z=(x-mean)/scale
    for label in (0,1): w[y==label]*=.5/w[y==label].sum()
    def loss(v):
        s=z@v[:-1]+v[-1]; d=w*(expit(s)-y)
        return np.sum(w*(np.logaddexp(0,s)-y*s))+.00005*np.dot(v[:-1],v[:-1]), np.r_[z.T@d+.0001*v[:-1],d.sum()]
    result=minimize(loss,np.zeros(z.shape[1]+1),jac=True,method='L-BFGS-B',options={'maxiter':500,'ftol':1e-10})
    if not result.success: raise RuntimeError(result.message)
    return dict(version=r.VERSION,features=list(r.FEATURES),mean=mean.tolist(),scale=scale.tolist(),weights=result.x[:-1].tolist(),bias=float(result.x[-1]))

def predict(rows, model):
    return [(row,r.rank(t.candidate_pool(row),model)) for row in rows]

def metrics(pred, cutoff):
    out={}
    for cond in t.CONDITIONS:
        rows=[(a,b) for a,b in pred if a['condition']==cond]
        neg=[(a,b) for a,b in rows if a['truth'] is None]
        out[cond]={'background':sum(any(c['model_score']>cutoff for c in b) for a,b in neg), 'background_cases':len(neg)}
        for kind in ('weak','medium','strong'):
            group=[(a,b) for a,b in rows if a['kind']==kind]
            out[cond][kind]=sum(any(c['model_score']>cutoff and hit(c,a['truth']) for c in b) for a,b in group)
            out[cond][kind+'_cases']=len(group)
    return out

def choose(pred, budgets):
    vals=sorted({c['model_score'] for a,b in pred if a['truth'] is None for c in b})
    vals=[-1.]+vals+[1.]
    for threshold in vals:
        m=metrics(pred,threshold)
        if all(m[k]['background']<=budgets[k] for k in t.CONDITIONS): return threshold
    raise RuntimeError('no threshold')

def main():
    train,tn,th,_,_=t.load_split('train'); val,vn,vh,_,_=t.load_split('validation')
    assert not th & vh
    old=json.loads((ART/'model.json').read_text(encoding='utf8')); weighted=fit(train)
    # Last holdout is reused only as exploratory evaluation, never claimed independent.
    files=list((t.cases.CASES/'holdout').glob('*.json'))
    test=[]; seen=set()
    for path in files:
        data=json.loads(path.read_text(encoding='utf8')); assert data['source_sha256'] not in th|vh|seen
        seen.add(data['source_sha256']); test.extend(data['cases'])
    assert len(files)==18
    va=predict(val,old); vc=predict(val,weighted)
    a=old['threshold']; am=metrics(va,a); budget={k:am[k]['background'] for k in t.CONDITIONS}
    b=choose(va,budget); c=choose(vc,budget)
    result={'note':'探索性结果：评估录音此前已看过，不是独立盲测；阈值只在验证集选定。','train_sources':len(tn),'validation_sources':len(vn),'evaluation_sources':len(files),'validation_budget':budget,'A':{'threshold':a,'validation':am,'evaluation':metrics(predict(test,old),a)},'B':{'threshold':b,'validation':metrics(va,b),'evaluation':metrics(predict(test,old),b)},'C':{'threshold':c,'validation':metrics(vc,c),'evaluation':metrics(predict(test,weighted),c)},'weighted_model':weighted}
    path=ART/'abc_exploratory_comparison.json'
    if path.exists(): raise FileExistsError(path)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    for name in ('A','B','C'): print(name,'threshold',result[name]['threshold'],'validation',result[name]['validation'],'evaluation',result[name]['evaluation'],flush=True)
if __name__=='__main__': main()
