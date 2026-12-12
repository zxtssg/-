"""Fetch ten CC-BY-4.0 external soundscapes and verify Zenodo's MD5 values.

The files are held out from all development and validation of the model.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import hashlib
import http.client
import json
import time

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'experiments'/'datasets'/'soundscape2026'
API='https://zenodo.org/api/records/20997635'


def read_range(url,start,end):
    req=Request(url,headers={'Range':f'bytes={start}-{end}','User-Agent':'other-clue-course/1.0'})
    for attempt in range(5):
        try:
            with urlopen(req,timeout=120) as response:
                if response.status!=206:raise IOError(f'Range not honored: {response.status}')
                data=response.read()
                if len(data)!=end-start+1:raise IOError('Incomplete range')
                return data
        except (OSError,EOFError,http.client.IncompleteRead,HTTPError):
            if attempt==4:raise
            time.sleep(min(20,2*(attempt+1)))


def fetch(item):
    index,info=item;url=info['links']['self'];size=int(info['size'])
    expected=info['checksum'].split(':',1)[1].lower()
    path=DEST/f'external_{index:02d}.wav'
    if path.is_file() and path.stat().st_size==size and hashlib.md5(path.read_bytes()).hexdigest()==expected:
        data=path.read_bytes()
    else:
        parts=[]
        for start in range(0,size,1024*1024):parts.append(read_range(url,start,min(size-1,start+1024*1024-1)))
        data=b''.join(parts)
        if len(data)!=size or hashlib.md5(data).hexdigest()!=expected:raise ValueError('Checksum mismatch: '+info['key'])
        temp=path.with_suffix('.part');temp.write_bytes(data);temp.replace(path)
    result={'id':path.stem,'file':path.name,'original_name':info['key'],'size':size,
            'upstream_md5':expected,'sha256':hashlib.sha256(data).hexdigest(),'split':'external_holdout'}
    print('VERIFIED',path.name,info['key'],flush=True)
    return result


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    with urlopen(Request(API,headers={'User-Agent':'other-clue-course/1.0'}),timeout=30) as r:meta=json.load(r)
    if meta['metadata']['license']['id']!='cc-by-4.0':raise ValueError('Unexpected upstream license')
    files=sorted((x for x in meta['files'] if x['key'].lower().endswith('.wav')),key=lambda x:x['key'])
    if len(files)!=10:raise ValueError(f'Expected 10 WAV files; got {len(files)}')
    if any(x['size']>12*1024*1024 for x in files):raise ValueError('Unexpected large upstream file')
    with ThreadPoolExecutor(max_workers=4) as pool:items=list(pool.map(fetch,enumerate(files,1)))
    manifest={'dataset':meta['metadata']['title'],'creator':'Magrath, Paul',
              'doi':'10.5281/zenodo.20997635','source':'https://zenodo.org/records/20997635',
              'license':'CC-BY-4.0','split':'external_holdout',
              'provenance':'Field soundscapes recorded in first-order ambisonics and rendered to stereo binaural audio.',
              'files':items}
    (DEST/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('EXTERNAL_MANIFEST_OK files=',len(items),flush=True)


if __name__=='__main__':main()
