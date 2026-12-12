"""Within-recording pairwise weak-target ranking (exploratory, not blind holdout)."""
from pathlib import Path
import json
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
import train_adaptive_ranker as t
import stereo_adaptive_ranker as r
from evaluate_real_stereo import hit
ROOT=Path(__file__).resolve().parents[1]; ART=ROOT/'experiments/adaptive_study'

def train_pairwise(rows,seed,hard_k=12,weak_weight=3.0,alpha=.01):
    allx=[]; pairs=[]; pweights=[]; pair_count=0; covered=0
    for row in rows:
        cand=t.candidate_pool(row)
        if not cand or row['truth'] is None: continue
        feats=np.stack([r.features(c) for c in cand]); scores=np.asarray(r.scores(cand,seed))
        pos=[i for i,c in enumerate(cand) if hit(c,row['truth'])]
        neg=[i for i,c in enumerate(cand) if i not in pos]
        if not pos or not neg: continue
        # Hard negatives are ranked only with the train-only seed model.
        neg=sorted(neg,key=lambda i:scores[i],reverse=True)[:hard_k]
        pairs.append((feats,pos,neg,weak_weight if row['kind']=='weak' else 1.0)); covered+=1
        allx.extend(feats)
    x=np.stack(allx); mean=x.mean(0); scale=x.std(0); scale[scale<1e-8]=1.;
    # Construct within-clip target-minus-hard-negative pair differences.
    ds=[]; ws=[]
    for feats,pos,neg,w in pairs:
        for i in pos:
            for j in neg:
                ds.append((feats[i]-feats[j])/scale); ws.append(w)
    d=np.stack(ds); w=np.asarray(ws,dtype=float); w/=w.sum(); pair_count=len(w)
    def objective(v):
        z=d@v; residual=w*(expit(z)-1.)
        loss=np.sum(w*np.logaddexp(0.,-z))+.5*alpha*np.dot(v,v)
        grad=d.T@residual+alpha*v
        return loss,grad
    opt=minimize(objective,np.zeros(x.shape[1]),jac=True,method='L-BFGS-B',options={'maxiter':500,'ftol':1e-11})
    if not opt.success: raise RuntimeError(opt.message)
    model={'version':r.VERSION,'features':list(r.FEATURES),'mean':mean.tolist(),'scale':scale.tolist(),'weights':opt.x.tolist(),'bias':0.,'training_objective':'within-recording pairwise logistic','hard_negative_top_k':hard_k,'weak_pair_weight':weak_weight,'regularization':alpha}
    return model,{'training_positive_clips':covered,'training_pairs':pair_count,'hard_negatives_per_target':hard_k,'optimizer':str(opt.message)}
def preds(rows,model): return [(row,r.rank(t.candidate_pool(row),model)) for row in rows]
def metrics(pp,cut):
 out={}
 for cond in t.CONDITIONS:
  g=[(row,cs) for row,cs in pp if row['condition']==cond]; bg=[(row,cs) for row,cs in g if row['truth'] is None]
  out[cond]={'background':sum(any(c['model_score']>cut for c in cs) for _,cs in bg),'background_cases':len(bg)}
  for kind in ('weak','medium','strong'):
   a=[(row,cs) for row,cs in g if row['kind']==kind]
   out[cond][kind]=sum(any(c['model_score']>cut and hit(c,row['truth']) for c in cs) for row,cs in a);out[cond][kind+'_cases']=len(a)
 return out
def select_cut(pp,budget):
 vals=sorted({c['model_score'] for row,cs in pp if row['truth'] is None for c in cs},reverse=True)
 trials=[]
 for cut in vals+[1.0]:
  m=metrics(pp,cut)
  if all(m[k]['background']<=budget[k] for k in t.CONDITIONS):
   trials.append((sum(m[k]['weak'] for k in t.CONDITIONS),sum(m[k][x] for k in t.CONDITIONS for x in ('weak','medium','strong')),-sum(m[k]['background'] for k in t.CONDITIONS),cut,m))
 return max(trials,key=lambda z:z[:4])
def main():
 train,tn,th,_,_=t.load_split('train'); val,vn,vh,_,_=t.load_split('validation'); assert not th&vh
 seed=json.loads((ART/'model.json').read_text(encoding='utf8'))
 model,diag=train_pairwise(train,seed)
 vp=preds(val,model); baseval=metrics(preds(val,seed),seed['threshold']); budget={k:baseval[k]['background'] for k in t.CONDITIONS}
 _,_,_,cut,valm=select_cut(vp,budget)
 # Prior evaluated locations are reused only as exploratory development diagnostics.
 files=sorted((t.cases.CASES/'holdout').glob('*.json')); test=[];seen=set()
 for p in files:
  d=json.loads(p.read_text(encoding='utf8')); assert d['source_sha256'] not in th|vh|seen;seen.add(d['source_sha256']);test.extend(d['cases'])
 assert len(files)==18
 base_test=metrics(preds(test,seed),seed['threshold']); new_test=metrics(preds(test,model),cut)
 report={'caveat':'探索性复验：18条录音此前已揭晓并参与过方案迭代，不是盲测；不可据此宣称泛化改进。','method':'同一注入录音内，以目标候选对比现有模型最高分的12个负候选，进行成对逻辑排序；弱目标对权重3；只在验证集按逐条件背景提醒不超过A基准选择阈值。','training_sources':len(tn),'validation_sources':len(vn),'exploratory_evaluation_sources':len(files),'training':diag,'validation_background_budget':budget,'selected_threshold':cut,'validation':valm,'A_existing_ranker_exploratory':base_test,'E_pairwise_exploratory':new_test,'model':model}
 out=ART/'pairwise_weak_exploratory.json'
 if out.exists(): raise FileExistsError(out)
 out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print('PAIRWISE_TRAIN',diag,'budget',budget,'threshold',cut)
 for c in t.CONDITIONS: print(c,'A weak/bg=',base_test[c]['weak'],base_test[c]['background'],'E weak/bg=',new_test[c]['weak'],new_test[c]['background'],'medium=',base_test[c]['medium'],'->',new_test[c]['medium'])
if __name__=='__main__':main()
