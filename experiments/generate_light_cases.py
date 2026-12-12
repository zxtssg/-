"""Generate grouped candidate features; external data is locked until freeze."""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
import stereo_locator
import stereo_locator_v2
from evaluate_real_stereo import audio_from_file,make_wav,RATE
from evaluate_satp_expanded import add_target

DATA=ROOT/'experiments'/'datasets'
CASES=DATA/'light_model_cases'
VERSION='light-cases-v1'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def extractor_hashes():
    return {str(p.relative_to(ROOT)):sha(p) for p in
            [ROOT/'backend/stereo_locator.py',ROOT/'backend/stereo_locator_v2.py',
             ROOT/'experiments/evaluate_real_stereo.py',ROOT/'experiments/evaluate_satp_expanded.py',Path(__file__)]}


def sources(split):
    if split=='external_holdout':
        directory=DATA/'soundscape2026'
        manifest=json.loads((directory/'manifest.json').read_text(encoding='utf8'))
        return [('external_'+x['id'],directory/x['file'],x['sha256']) for x in manifest['files']]
    directory=DATA/'satp'
    manifest=json.loads((directory/'manifest_complete.json').read_text(encoding='utf8'))
    return [('satp_'+Path(x['file']).stem,directory/x['file'],x['sha256'])
            for x in manifest['files'] if x['split']==split]


def check_external_freeze(path):
    frozen=json.loads(path.read_text(encoding='utf8'))
    if frozen.get('experiment')!='light-ranker-v1':raise ValueError('Unexpected freeze file')
    for name,expected in frozen['hashes_sha256'].items():
        actual=sha(ROOT/name)
        if actual!=expected:raise ValueError('Frozen file changed: '+name)
    for name,expected in frozen['case_hashes_sha256'].items():
        if sha(ROOT/name)!=expected:raise ValueError('Frozen development cases changed: '+name)
    if frozen['external_manifest_sha256']!=sha(DATA/'soundscape2026'/'manifest.json'):
        raise ValueError('External manifest does not match pre-test freeze')


def extract(source_id,path,expected,split):
    if sha(path)!=expected:raise ValueError('Source hash mismatch: '+str(path))
    target=CASES/split/(source_id+'.json')
    hashes=extractor_hashes()
    if target.exists():
        existing=json.loads(target.read_text(encoding='utf8'))
        if (existing.get('source_sha256')==expected and existing.get('generator_version')==VERSION and
                existing.get('extractor_hashes')==hashes):
            print('CACHED',split,source_id,flush=True);return
        raise FileExistsError('Existing case file was created with different inputs: '+str(target))
    samples=audio_from_file(path);rows=[]
    for offset in (0,9,18):
        background=samples[offset*RATE:(offset+8)*RATE]
        if len(background)!=8*RATE:raise ValueError('Recording shorter than 26 seconds: '+str(path))
        for kind in ('natural','weak','medium','strong'):
            if kind=='natural':signal,truth=background.copy(),None
            else:signal,truth=add_target(background,source_id,offset,kind)
            for gain in ('none','left_055','right_055'):
                x=signal.copy()
                if gain=='left_055':x[:,0]*=.55
                if gain=='right_055':x[:,1]*=.55
                raw=make_wav(x)
                v1=stereo_locator.locate(raw)['candidates']
                corrected=stereo_locator_v2.locate(raw)['candidates']
                rows.append({'source':source_id,'offset_s':offset,'kind':kind,'condition':gain,
                             'truth':truth,'original':v1,'adjusted':corrected})
    target.parent.mkdir(parents=True,exist_ok=True)
    payload={'generator_version':VERSION,'source':source_id,'source_sha256':expected,
             'split':split,'extractor_hashes':hashes,'cases':rows}
    target.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('GENERATED',split,source_id,'cases=',len(rows),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--split',choices=('train','validation','external_holdout'),required=True)
    parser.add_argument('--freeze',help='Project-relative frozen model manifest, required for external test')
    args=parser.parse_args()
    if args.split=='external_holdout':
        if not args.freeze:raise ValueError('External test requires frozen model and code')
        path=(ROOT/args.freeze).resolve()
        if ROOT.resolve() not in path.parents:raise ValueError('Freeze file must be inside project')
        check_external_freeze(path)
    selected=sources(args.split)
    if not selected:raise ValueError('No sources for split')
    for item in selected:extract(*item,args.split)
    print('CASES_COMPLETE',args.split,'sources=',len(selected),flush=True)
