"""Expand SATP source-disjoint evaluation without rewriting the prior manifest."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
from fetch_satp_subset import DEST, fetch

EXTRA = {
    # Never use previously inspected sources as the new test group.
    'E02':'development', 'E10':'development', 'KT01':'development',
    'OS01c':'development', 'W11a':'development',
    'W06':'validation', 'W22':'validation',
    'E05':'holdout', 'E11b':'holdout', 'E12b':'holdout',
    'W16':'holdout', 'W23a':'holdout',
}


def main():
    old=json.loads((DEST/'manifest.json').read_text(encoding='utf8'))
    previous=[]
    for item in old['files']:
        p=DEST/item['file']
        if hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('Previously downloaded recording does not match manifest: '+p.name)
        previous.append({**item,'previous_split':item['split'],'split':'development'})
    if set(EXTRA) & {Path(x['file']).stem for x in previous}:
        raise ValueError('New and previously inspected sources must not overlap')
    existing_path=DEST/'manifest_expanded.json'
    existing=json.loads(existing_path.read_text(encoding='utf8')) if existing_path.exists() else {'files':[]}
    cached={Path(item['file']).stem:item for item in existing['files']}
    def fetch_or_verify(pair):
        name,split=pair;item=cached.get(name);p=DEST/(name+'.wav')
        if item and p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==item['sha256']:
            print('VERIFIED_CACHED',name,split,flush=True)
            return {**item,'split':split}
        return fetch(pair)
    with ThreadPoolExecutor(max_workers=6) as pool:
        additional=list(pool.map(fetch_or_verify,EXTRA.items()))
    result={k:v for k,v in old.items() if k!='files'}
    result.update({'files':previous+additional,'experiment':'expanded-20261208',
                   'split_policy':'All eight previously inspected files are development; unseen files reserved for validation and holdout.',
                   'note':'Source-file disjoint, not guaranteed independent recording sessions, areas or locations.'})
    path=DEST/'manifest_expanded.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    for split in ('development','validation','holdout'):
        print(split, sum(x['split']==split for x in result['files']), flush=True)
    print('MANIFEST_EXPANDED',path,flush=True)


if __name__=='__main__': main()
