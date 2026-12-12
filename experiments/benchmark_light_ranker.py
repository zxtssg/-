"""Measure complete locator computation on the already-frozen external audio."""
from __future__ import annotations
import hashlib
import json
import os
import platform
import sys
import time
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
import stereo_locator
import stereo_locator_v2
import stereo_locator_v2_fusion
from stereo_light_ranker import pool,rank
from evaluate_real_stereo import audio_from_file,make_wav,RATE
from generate_light_cases import check_external_freeze

ART=ROOT/'experiments'/'light_model_study'
DATA=ROOT/'experiments'/'datasets'/'soundscape2026'


def run(method,raw,model,thresholds):
    if method=='v1':
        c=stereo_locator.locate(raw)['candidates']
        return [x for x in c if x['score']>thresholds['v1']]
    if method=='fusion':
        c=stereo_locator_v2_fusion.locate(raw)['candidates']
        return [x for x in c if x['score']>thresholds['fusion']]
    if method=='model':
        original=stereo_locator.locate(raw)['candidates']
        adjusted=stereo_locator_v2.locate(raw)['candidates']
        c=rank(pool(original,adjusted),model)
        return [x for x in c if x['model_score']>thresholds['model']]
    raise ValueError('Unexpected method')


def main():
    out=ART/'performance_report.json'
    if out.exists():raise FileExistsError('Performance report already exists')
    if not (ART/'external_holdout_report.json').exists():raise ValueError('External test must be completed first')
    check_external_freeze(ART/'freeze.json')
    model=json.loads((ART/'model.json').read_text(encoding='utf8'))
    freeze=json.loads((ART/'freeze.json').read_text(encoding='utf8'))
    metadata=json.loads((DATA/'manifest.json').read_text(encoding='utf8'))
    records=[];names=('v1','fusion','model')
    for item in metadata['files']:
        path=DATA/item['file']
        if hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('SHA mismatch')
        samples=audio_from_file(path);raw=make_wav(samples[:8*RATE])
        if not records:
            for method in names:run(method,raw,model,freeze['thresholds'])
        # Rotate the execution order to reduce systematic order bias.
        for repeat in range(3):
            order=names[repeat:]+names[:repeat]
            for method in order:
                started=time.perf_counter();cpu=time.process_time()
                candidates=run(method,raw,model,freeze['thresholds'])
                records.append({'source':item['id'],'repeat':repeat,'method':method,
                                'wall_seconds':time.perf_counter()-started,
                                'cpu_seconds':time.process_time()-cpu,'candidate_count':len(candidates)})
    summary={}
    for method in names:
        group=[x for x in records if x['method']==method]
        summary[method]={'runs':len(group),'median_wall_seconds':float(np.median([x['wall_seconds'] for x in group])),
                         'p95_wall_seconds':float(np.percentile([x['wall_seconds'] for x in group],95)),
                         'median_process_cpu_seconds':float(np.median([x['cpu_seconds'] for x in group]))}
    result={'environment':{'platform':platform.platform(),'python':sys.version.split()[0],
                           'openblas_num_threads':os.environ.get('OPENBLAS_NUM_THREADS'),
                           'omp_num_threads':os.environ.get('OMP_NUM_THREADS')},
            'sample':'10 external original recordings, first 8 seconds each, 3 repeats per method',
            'measured':'candidate generation + thresholding / model ranking; excludes WAV I/O and resampling',
            'caveats':'single local run; recordings correlated; CPU timer resolution may be coarse; not cloud throughput',
            'summary':summary,'records':records}
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
    print('PERFORMANCE_REPORT',out,flush=True)


if __name__=='__main__':main()
