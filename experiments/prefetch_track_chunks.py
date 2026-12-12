"""Resumable-independent transport: 1 MiB HTTP ranges; preserve chosen data/CRC."""
from pathlib import Path
import sys,json,hashlib,struct,zlib
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'experiments'))
import fetch_isd_london_subset as chunks
import fetch_adaptive_holdout as ad
import fetch_urban_world_subset as org
ART=ROOT/'experiments/adaptive_study';D=ROOT/'experiments/datasets/urban_world_track_test';D.mkdir(exist_ok=True,parents=True)
select=json.loads((ART/'track_unified_new_selection.json').read_text(encoding='utf8'))['files'];idx,_=ad.central_index()
def job(x):
 p=D/(x['id']+'.wav');start,compressed,crc,length=idx['binaural/'+x['upstream_name']]
 if p.exists():
  b=p.read_bytes()
  if len(b)==length and format(zlib.crc32(b),'08x')==crc:print('CHUNK_CACHED',x['id'],flush=True);return
  raise FileExistsError(p)
 end=start+30+4096+compressed-1;raw=chunks.get(org.URL,start,end,org.SIZE);head=struct.unpack_from('<IHHHHHIIIHH',raw);nl,xl=head[-2:]
 if head[0]!=0x04034b50 or head[3]!=8 or raw[30:30+nl].decode('utf8')!='binaural/'+x['upstream_name']:raise ValueError('member header mismatch')
 data=zlib.decompress(raw[30+nl+xl:30+nl+xl+compressed],-15)
 if len(data)!=length or format(zlib.crc32(data),'08x')!=crc:raise ValueError('member checksum mismatch')
 tmp=p.with_suffix('.part');tmp.write_bytes(data);tmp.replace(p);print('CHUNK_VERIFIED',x['id'],flush=True)
with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(job,select))
print('CHUNK_FETCH_OK',len(select),flush=True)
