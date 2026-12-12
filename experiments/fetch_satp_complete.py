"""Fetch the seven remaining SATP WAVs; preserve prior manifests and results."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
from fetch_satp_subset import DEST,fetch

REMAINING=('CG04','CG07','E09','OS01d','VP01b','W01','W15')
# Validation is source-disjoint but has already been inspected in earlier work.
# It is development data, not an untouched test set.
VALIDATION={'W06','W22'}


def main():
    old=json.loads((DEST/'manifest_expanded.json').read_text(encoding='utf8'))
    previous=[]
    for item in old['files']:
        p=DEST/item['file']
        if hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('Hash mismatch: '+p.name)
        previous.append({**item,'prior_split':item['split'],
                         'split':'validation' if p.stem in VALIDATION else 'train'})
    if set(REMAINING)&{Path(x['file']).stem for x in previous}:raise ValueError('Duplicate source')
    with ThreadPoolExecutor(max_workers=3) as pool:
        new=list(pool.map(fetch,((name,'train') for name in REMAINING)))
    combined=previous+new
    if len(combined)!=27 or len({x['file'] for x in combined})!=27:raise ValueError('Unexpected source count')
    meta={k:v for k,v in old.items() if k!='files'}
    meta.update({'experiment':'light-model-20261208',
                 'note':'Validation recordings have been inspected previously; only the separate external dataset is held out.',
                 'files':combined})
    (DEST/'manifest_complete.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    for split in ('train','validation'):print(split,sum(x['split']==split for x in combined),flush=True)
    print('SATP_COMPLETE_MANIFEST_OK',flush=True)


if __name__=='__main__':main()
