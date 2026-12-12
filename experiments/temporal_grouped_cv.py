"""Three grouped rotations; historical data, no independent blind test."""
import json, hashlib
from pathlib import Path
import temporal_weak_experiment as t
p=Path(__file__).resolve().parents[1]/'experiments'/'adaptive_study'; doc=json.loads((p/'temporal_weak_exploratory.json').read_text(encoding='utf8')); src=doc['sources']; original=doc['cases']; assert len(src)==18
base=json.loads((p/'model.json').read_text(encoding='utf8'));folds=[]
for fold in range(3):
    ids=[set(x['id'] for x in src[i*6:(i+1)*6]) for i in range(3)]
    train,val,test=ids[fold],ids[(fold+1)%3],ids[(fold+2)%3]; assert not (train&val or train&test or val&test)
    rows=[dict(row,split='train' if row['source'] in train else 'validation' if row['source'] in val else 'evaluation') for row in original]
    model=t.fit(rows); vr=[x for x in rows if x['split']=='validation']; er=[x for x in rows if x['split']=='evaluation']
    va=t.evaluate(vr,None,base['threshold']); budget={c:va[c]['background']['alerts'] for c in t.m.CONDITIONS}; vals=sorted({s for row in vr if row['shape']=='background' for s in t.scores(row,model)})+[1.]; trials=[]
    for cutoff in vals:
        result=t.evaluate(vr,model,cutoff)
        if all(result[c]['background']['alerts']<=budget[c] for c in t.m.CONDITIONS):
            trials.append((sum(result[c][sh]['hits'] for c in t.m.CONDITIONS for sh in t.m.SHAPES),cutoff,result))
    _,cutoff,vm=max(trials,key=lambda v:v[:2]); a=t.evaluate(er,None,base['threshold']); b=t.evaluate(er,model,cutoff)
    folds.append({'train_sources':sorted(train),'validation_sources':sorted(val),'evaluation_sources':sorted(test),'budget':budget,'threshold':cutoff,'validation':vm,'baseline':a,'temporal':b})
    print('FOLD',fold,'budget',budget,'threshold',cutoff,flush=True)
    for c in t.m.CONDITIONS:print(c,'tone/pulse/chirp/bg',[(a[c][s]['alerts'] if s=='background' else a[c][s]['hits'],b[c][s]['alerts'] if s=='background' else b[c][s]['hits']) for s in (*t.m.SHAPES,'background')],flush=True)
report={'note':'探索性分组轮换：18条声源均已研究，6训练/6调阈值/6评估，3轮；同一录音不跨组。每轮验证背景由12增至18段/声道，不能代表独立新数据，不能视为最终盲测。','input_sha256':hashlib.sha256((p/'temporal_weak_exploratory.json').read_bytes()).hexdigest(),'folds':folds}
out=p/'temporal_grouped_cv_exploratory.json'
if out.exists():raise FileExistsError(out)
out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
