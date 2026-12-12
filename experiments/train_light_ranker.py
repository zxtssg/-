"""Fit and validate a small explainable logistic candidate ranker (no sklearn)."""
from __future__ import annotations
import hashlib
import json
import sys
import time
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from stereo_light_ranker import VERSION,FEATURES,features,pool,rank
from stereo_locator_v2_fusion import merge
from evaluate_real_stereo import hit
from generate_light_cases import extractor_hashes

CASES=ROOT/'experiments'/'datasets'/'light_model_cases'
ART=ROOT/'experiments'/'light_model_study'
REGULARIZATION=(.0001,.001,.01,.1)


def load_cases(split,expected_manifest):
    selected=[x for x in expected_manifest['files'] if x['split']==split]
    rows=[];sources=[]
    for item in selected:
        source='satp_'+Path(item['file']).stem
        path=CASES/split/(source+'.json')
        data=json.loads(path.read_text(encoding='utf8'))
        if (data['source_sha256']!=item['sha256'] or data['source']!=source or data['split']!=split or
                data.get('extractor_hashes')!=extractor_hashes()):
            raise ValueError('Unexpected cached case source: '+str(path))
        if len(data['cases'])!=36:raise ValueError('Unexpected case count: '+str(path))
        rows.extend(data['cases']);sources.append(source)
    if len(set(sources))!=len(sources) or not rows:raise ValueError('Empty or duplicated sources')
    return rows,sources


def arrays(rows):
    x=[];y=[]
    for row in rows:
        for candidate in pool(row['original'],row['adjusted']):
            x.append(features(candidate));y.append(int(row['truth'] is not None and hit(candidate,row['truth'])))
    if not x or len(set(y))!=2:raise ValueError('Training requires both positive and negative candidates')
    return np.stack(x),np.asarray(y,dtype=np.float64)


def fit(x,y,regularization):
    mean=x.mean(axis=0);scale=x.std(axis=0);scale[scale<1e-8]=1.
    z=(x-mean)/scale
    positive=int(y.sum());negative=len(y)-positive
    sample_weight=np.where(y==1,.5/positive,.5/negative)
    def objective(theta):
        logits=z@theta[:-1]+theta[-1]
        loss=float(np.sum(sample_weight*(np.logaddexp(0,logits)-y*logits))+.5*regularization*np.dot(theta[:-1],theta[:-1]))
        residual=sample_weight*(expit(logits)-y)
        gradient=np.r_[z.T@residual+regularization*theta[:-1],np.sum(residual)]
        return loss,gradient
    result=minimize(objective,np.zeros(z.shape[1]+1),jac=True,method='L-BFGS-B',options={'maxiter':500,'ftol':1e-10})
    if not result.success:raise RuntimeError('Training failed: '+str(result.message))
    return {'version':VERSION,'features':list(FEATURES),'mean':mean.tolist(),'scale':scale.tolist(),
            'weights':result.x[:-1].tolist(),'bias':float(result.x[-1]),'regularization':regularization,
            'model_type':'class-balanced L2 logistic regression',
            'score_note':'Candidate ranking score; not a calibrated probability.'}


def ordered(row,method,model=None):
    if method=='v1':return [dict(x,source='original') for x in row['original']]
    if method=='fusion':return merge(row['original'],row['adjusted'])
    if method=='model':return rank(pool(row['original'],row['adjusted']),model)
    raise ValueError('Unknown method')


def max_score(row,method,model=None):
    c=ordered(row,method,model)
    name='model_score' if method=='model' else 'score'
    return max((float(x[name]) for x in c),default=0.0)


def threshold(rows,method,model=None):
    negative=sorted(max_score(row,method,model) for row in rows if row['truth'] is None)
    if not negative:raise ValueError('No validation no-injection examples')
    return negative[int(np.ceil(len(negative)*.9))-1]


def evaluate(rows,method,cutoff,model=None):
    score_key='model_score' if method=='model' else 'score'
    details=[];ranking_seconds=[]
    for row in rows:
        started=time.perf_counter(); ranked=ordered(row,method,model)
        ranking_seconds.append(time.perf_counter()-started)
        candidates=[x for x in ranked if float(x[score_key])>cutoff]
        truth=row['truth'];correct=bool(truth is not None and any(hit(c,truth) for c in candidates))
        oracle=bool(truth is not None and any(hit(c,truth) for c in pool(row['original'],row['adjusted'])))
        details.append({'source':row['source'],'offset_s':row['offset_s'],'kind':row['kind'],
                        'condition':row['condition'],'truth':truth,'hit':correct,'alert':bool(candidates),
                        'pool_oracle':oracle,'candidates':candidates})
    summary={}
    for condition in ('none','left_055','right_055'):
        positive=[x for x in details if x['condition']==condition and x['truth'] is not None]
        negative=[x for x in details if x['condition']==condition and x['truth'] is None]
        summary[condition]={'positive_cases':len(positive),'top3_hits':sum(x['hit'] for x in positive),
                            'pool_oracle_hits':sum(x['pool_oracle'] for x in positive),
                            'unmodified_background_cases':len(negative),
                            'background_alerts':sum(x['alert'] for x in negative)}
    per_source={}
    for source in sorted({x['source'] for x in details}):
        positives=[x for x in details if x['source']==source and x['truth'] is not None]
        negatives=[x for x in details if x['source']==source and x['truth'] is None]
        per_source[source]={'positive_cases':len(positives),'top3_hits':sum(x['hit'] for x in positives),
                            'background_cases':len(negatives),'background_alerts':sum(x['alert'] for x in negatives)}
    return {'threshold':float(cutoff),'summary':summary,'per_source':per_source,
            'median_cached_candidate_ranking_ms':float(np.median(ranking_seconds)*1000),'cases':details}


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    ART.mkdir(parents=True,exist_ok=True)
    outputs=[ART/'model.json',ART/'validation_report.json',ART/'freeze.json']
    if any(p.exists() for p in outputs):raise FileExistsError('Model artifacts already exist; preserve the prior run')
    satp=ROOT/'experiments/datasets/satp/manifest_complete.json'
    ext=ROOT/'experiments/datasets/soundscape2026/manifest.json'
    manifest=json.loads(satp.read_text(encoding='utf8'));external=json.loads(ext.read_text(encoding='utf8'))
    train,train_sources=load_cases('train',manifest);validation,val_sources=load_cases('validation',manifest)
    if set(train_sources)&set(val_sources):raise ValueError('Source leakage between training and validation')
    if ({x['sha256'] for x in manifest['files'] if x['split']=='train'} &
            {x['sha256'] for x in manifest['files'] if x['split']=='validation'}):
        raise ValueError('Identical source WAV appears in training and validation')
    if {x['sha256'] for x in manifest['files']}&{x['sha256'] for x in external['files']}:
        raise ValueError('A source WAV occurs in both SATP and the external dataset')
    x,y=arrays(train);trials=[]
    for alpha in REGULARIZATION:
        model=fit(x,y,alpha);cutoff=threshold(validation,'model',model)
        result=evaluate(validation,'model',cutoff,model)
        hits=sum(z['top3_hits'] for z in result['summary'].values())
        alerts=sum(z['background_alerts'] for z in result['summary'].values())
        trials.append((hits,-alerts,alpha,model,cutoff))
        print('VALIDATION_TRIAL alpha=',alpha,'hits=',hits,'background_alerts=',alerts,flush=True)
    best=max(trials,key=lambda value:(value[0],value[1],value[2]))
    _,_,alpha,model,model_threshold=best
    thresholds={'model':model_threshold,'v1':threshold(validation,'v1'),'fusion':threshold(validation,'fusion')}
    model.update({'threshold':model_threshold,'selection':'validation top-3 hits, then fewer alerts, then larger L2',
                  'training_candidate_count':len(y),'training_positive_candidates':int(y.sum()),
                  'training_sources':train_sources,'validation_sources':val_sources})
    report={'train_sources':len(train_sources),'validation_sources':len(val_sources),'training_cases':len(train),
            'validation_cases':len(validation),'candidate_count':len(y),'positive_candidate_count':int(y.sum()),
            'chosen_regularization':alpha,'thresholds':thresholds,
            'trials':[{'alpha':a,'hits':h,'background_alerts':-neg} for h,neg,a,_,_ in trials],
            'methods':{name:evaluate(validation,name,thresholds[name],model if name=='model' else None)
                       for name in ('v1','fusion','model')}}
    (ART/'model.json').write_text(json.dumps(model,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    (ART/'validation_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    files=['backend/stereo_locator.py','backend/stereo_locator_v2.py','backend/stereo_locator_v2_fusion.py',
           'backend/stereo_light_ranker.py','experiments/generate_light_cases.py','experiments/train_light_ranker.py',
           'experiments/evaluate_light_ranker.py',
           'experiments/evaluate_real_stereo.py','experiments/evaluate_satp_expanded.py','experiments/LIGHT_MODEL_PROTOCOL.md',
           'experiments/light_model_study/model.json','experiments/light_model_study/validation_report.json']
    freeze={'experiment':'light-ranker-v1','selected_alpha':alpha,'thresholds':thresholds,
            'external_manifest_sha256':sha(ext),'satp_manifest_sha256':sha(satp),
            'case_hashes_sha256':{str(p.relative_to(ROOT)):sha(p) for split in ('train','validation')
                                  for p in sorted((CASES/split).glob('*.json'))},
            'hashes_sha256':{name:sha(ROOT/name) for name in files}}
    (ART/'freeze.json').write_text(json.dumps(freeze,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('MODEL_TRAINED sources=',len(train_sources),'candidates=',len(y),'positive=',int(y.sum()),'alpha=',alpha,flush=True)
    print('MODEL_AND_THRESHOLDS_FROZEN',flush=True)


if __name__=='__main__':main()
