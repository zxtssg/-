"""Compare raw/corrected candidate merge policies using paired recorded outputs.

Use development to choose a single policy before running the independent
holdout. This is a ranking experiment, not a change to the game default.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from evaluate_real_stereo import hit

ROOT=Path(__file__).resolve().parents[1]


def same_event(a,b):
    return (a['channel']==b['channel'] and abs(a['frequency_hz']-b['frequency_hz'])<100
            and a['start']<b['end'] and b['start']<a['end'])


def merge(raw,adjusted,policy):
    # Start with either the top one or top two raw predictions, then alternate.
    if policy=='raw1': schedule=[(raw,0),(adjusted,0),(raw,1),(adjusted,1),(raw,2),(adjusted,2)]
    elif policy=='raw2':schedule=[(raw,0),(raw,1),(adjusted,0),(raw,2),(adjusted,1),(adjusted,2)]
    elif policy=='adjusted1':schedule=[(adjusted,0),(raw,0),(adjusted,1),(raw,1),(adjusted,2),(raw,2)]
    else: raise ValueError('Unknown policy')
    result=[]
    for candidates,i in schedule:
        if i<len(candidates) and not any(same_event(candidates[i],x) for x in result):
            result.append(candidates[i])
            if len(result)==3:break
    return result


def paired(raw,adjusted):
    if raw['source_files']!=adjusted['source_files'] or len(raw['cases'])!=len(adjusted['cases']):
        raise ValueError('Mismatched sources or case count')
    for x,y in zip(raw['cases'],adjusted['cases']):
        if any(x[k]!=y[k] for k in ('source','offset_s','condition','level','truth')):
            raise ValueError('Cases must match exactly')
        yield x,y


def evaluate(raw,adjusted,policy):
    out=[]
    for x,y in paired(raw,adjusted):
        candidates=merge(x['candidates'],y['candidates'],policy)
        out.append({'source':x['source'],'offset_s':x['offset_s'],'condition':x['condition'],'level':x['level'],
                    'truth':x['truth'],'candidates':candidates,
                    'hit':any(hit(c,x['truth']) for c in candidates), 'v1_hit':x['hit'],'v2_hit':y['hit']})
    summary={}
    for condition in ('none','left_055','right_055'):
        cases=[x for x in out if x['condition']==condition]
        summary[condition]={'cases':len(cases),'top3_hits':sum(x['hit'] for x in cases),
                            'v1_hits':sum(x['v1_hit'] for x in cases),'v2_hits':sum(x['v2_hit'] for x in cases)}
    per_source={}
    for source in raw['source_files']:
        name=Path(source).stem;cases=[x for x in out if x['source']==name]
        per_source[name]={'cases':len(cases),'fusion_hits':sum(x['hit'] for x in cases),
                          'v1_hits':sum(x['v1_hit'] for x in cases)}
    return {'policy':policy,'split':raw['split'],'summary':summary,'per_source':per_source,'cases':out}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--v1',required=True);p.add_argument('--v2',required=True)
    p.add_argument('--policy',choices=('raw1','raw2','adjusted1'),required=True);p.add_argument('--output',required=True)
    args=p.parse_args();raw=json.loads((ROOT/args.v1).read_text(encoding='utf8'));adj=json.loads((ROOT/args.v2).read_text(encoding='utf8'))
    result=evaluate(raw,adj,args.policy);target=(ROOT/args.output).resolve()
    if ROOT.resolve() not in target.parents:raise ValueError('Output must remain inside project')
    if target.exists():raise FileExistsError(f'Output exists: {target}')
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'policy':result['policy'],'split':result['split'],'summary':result['summary'],
                      'per_source':result['per_source']},ensure_ascii=False,indent=2))
    print('OUTPUT',target)
