"""Fetch eight CC-BY 4.0 SATP recordings without downloading the whole ZIP.

Each file is checked against the ZIP's CRC and recorded with SHA-256. We fetch
only named files via HTTPS Range requests; no archive paths are extracted.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import quote
import hashlib
import http.client
import io
import json
import zipfile
import zlib
import time

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'experiments' / 'datasets' / 'satp'
URL = 'https://zenodo.org/api/records/18715282/files/SATP%20WAV.zip/content'
SIZE = 198110877
FILES = {'CG01': 'development', 'CT301': 'development', 'E01b': 'development',
         'HR01': 'development', 'N1': 'validation', 'LS06': 'validation',
         'RPJ01': 'holdout', 'W09': 'holdout'}


class RemoteZip(io.RawIOBase):
    def __init__(self): self.pos = 0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else (self.pos + offset if whence == 1 else SIZE + offset)
        return self.pos
    def read(self, n=-1):
        if n < 0: n = SIZE-self.pos
        n=min(n,SIZE-self.pos)
        if n <= 0: return b''
        result=[]
        while n:
            size=min(n,1024*1024);start=self.pos;end=start+size-1
            req=Request(URL,headers={'Range':f'bytes={start}-{end}','User-Agent':'other-clue-course/1.0'})
            for attempt in range(3):
                try:
                    with urlopen(req,timeout=120) as response:
                        if response.status != 206: raise RuntimeError(f'Server did not honor Range: {response.status}')
                        data=response.read()
                    if len(data)!=size: raise IOError(f'Incomplete range: {len(data)}/{size}')
                    break
                except (OSError,EOFError,http.client.IncompleteRead):
                    if attempt==2: raise
                    time.sleep(attempt+1)
            result.append(data);self.pos+=size;n-=size
        return b''.join(result)


def fetch(item):
    name, split=item
    path=DEST/(name+'.wav')
    with zipfile.ZipFile(RemoteZip()) as archive:
        info=archive.getinfo(f'SATP WAV/{name}.wav')
        if path.exists() and path.stat().st_size==info.file_size and zlib.crc32(path.read_bytes())==info.CRC:
            data=path.read_bytes()
        else:
            # zipfile verifies the original archive CRC while reading.
            for attempt in range(3):
                try:
                    data=archive.read(info)
                    break
                except (OSError,EOFError,http.client.IncompleteRead):
                    if attempt==2: raise
                    time.sleep(1+attempt)
    path.write_bytes(data)
    result={'file':path.name, 'split':split, 'bytes':len(data),
            'zip_crc32':format(info.CRC,'08x'),'sha256':hashlib.sha256(data).hexdigest()}
    print(f'FETCHED {name} {split} {len(data)} bytes CRC32={result["zip_crc32"]}',flush=True)
    return result


if __name__ == '__main__':
    DEST.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        items=list(pool.map(fetch,FILES.items()))
    manifest={'dataset':'Soundscape Attributes Translation Project (SATP) Dataset',
              'authors':'Tin Oberman, Andrew Mitchell, Francesco Aletta, José Antonio Almagro Pastor, Kristian Jambrošić, Jian Kang',
              'doi':'10.5281/zenodo.18715282','license':'CC-BY-4.0',
              'source':'https://zenodo.org/records/18715282',
              'archive':'https://zenodo.org/records/18715282/files/SATP%20WAV.zip',
              'method':'Selected ZIP members fetched via HTTP byte ranges; ZIP CRC32 verified; WAV SHA-256 recorded.',
              'files':items}
    (DEST/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('MANIFEST',DEST/'manifest.json',flush=True)
