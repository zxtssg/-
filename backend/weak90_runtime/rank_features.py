"""Truth-free within-window candidate normalization and scoring."""
import numpy as np

def encode(X,old_model):
 X=np.asarray(X,dtype=float)
 if X.ndim!=2 or X.shape[1]!=14 or len(X)==0:raise ValueError('expected nonempty n-by-14 features')
 # Search depth can vary; compare each candidate with the first 100 eligible
 # candidates, preventing the background reference from drifting with depth.
 ref=X[:100];q25=np.quantile(ref,.25,axis=0);q50=np.quantile(ref,.50,axis=0);q75=np.quantile(ref,.75,axis=0)
 relative=np.clip((X-q50)/(q75-q25+.05),-8.,8.)
 prior=old_model.predict_proba(X)[:,1,None]
 result=np.column_stack([X,relative,prior]);assert np.isfinite(result).all();return result

def score(model,X,old_model,kind):
 F=encode(X,old_model)
 if kind=='pairwise':return np.asarray(model.decision_function(F),float)
 return np.asarray(model.predict_proba(F)[:,1],float)
