"""Chunked range downloader with CRC verification; keeps cached chunks for retry."""
from pathlib import Path
import sys,json,hashlib,struct,zlib,time,concurrent.futures
from urllib.request import Request,urlopen
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'experiments'));import fetch_adaptive_holdout as ad,fetch_urban_world_subset as src
ART=ROOT/'experiments/adaptive_study';DEST=ROOT/'experiments/datasets/urban_world_guard_holdout';CHUNK=DEST/'chunks';sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
f=json.loads((ART/'sweep_guard_holdout_freeze.json').read_text(encoding='utf8'));sel=json.loads((ART/'sweep_guard_holdout_selection.json').read_text(encoding='utf8'))
for p,h in f['hashes'].items():assert sha(ROOT/p)==h
assert sel['freeze_sha256']==sha(ART/'sweep_guard_holdout_freeze.json');index,index_sha=ad.central_index();DEST.mkdir(exist_ok=True);CHUNK.mkdir(exist_ok=True);jobs=[]
for x in sel['files']:
 start,size,crc,_=index['binaural/'+x['upstream_name']];x.update({'_start':start,'_size':size,'_crc':crc});p=DEST/(x['id']+'.wav')
 if p.exists():
  assert p.stat().st_size==17280080 and format(zlib.crc32(p.read_bytes()),'08x')==crc
  continue
 end=start+30+4096+size-1
 for a in range(start,end+1,2*1024*1024):jobs.append((x['id'],a,min(end,a+2*1024*1024-1)))
def chunk(job):
 id,a,b=job;p=CHUNK/f'{id}_{a}.bin'
 if p.exists() and p.stat().st_size==b-a+1:return p
 for attempt in range(5):
  try:
   req=Request(src.URL,headers={'Range':f'bytes={a}-{b}','User-Agent':'other-clue-course/1.0'})
   with urlopen(req,timeout=50) as response:
    if response.status!=206 or response.headers.get('Content-Range')!=f'bytes {a}-{b}/{src.SIZE}':raise OSError('invalid range')
    data=response.read()
   if len(data)!=b-a+1:raise OSError('truncated')
   tmp=p.with_suffix('.tmp');tmp.write_bytes(data);tmp.replace(p);print('CHUNK_OK',id,a,flush=True);return p
  except Exception as exc:
   print('CHUNK_RETRY',id,a,attempt+1,str(exc)[:100],flush=True)
   if attempt==4:raise
   time.sleep(attempt+1)
with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:list(pool.map(chunk,jobs))
files=[]
for x in sel['files']:
 p=DEST/(x['id']+'.wav');start=x['_start'];size=x['_size'];crc=x['_crc']
 if not p.exists():
  end=start+30+4096+size-1;raw=b''.join((CHUNK/f"{x['id']}_{a}.bin").read_bytes() for a in range(start,end+1,2*1024*1024));header=struct.unpack_from('<IHHHHHIIIHH',raw);assert header[0]==0x04034b50 and header[3]==8 and not(header[2]&1);nl,el=header[-2:];assert raw[30:30+nl].decode('utf8')=='binaural/'+x['upstream_name'];z=30+nl+el;data=zlib.decompress(raw[z:z+size],-15);assert len(data)==17280080 and format(zlib.crc32(data),'08x')==crc;tmp=p.with_suffix('.part');tmp.write_bytes(data);tmp.replace(p)
 files.append({'id':x['id'],'file':p.name,'city':x['city'],'location':x['location'],'upstream_name':x['upstream_name'],'bytes':p.stat().st_size,'zip_crc32':crc,'sha256':sha(p),'split':'holdout'})
old=[p for p in (ROOT/'experiments/datasets').rglob('*.wav') if DEST not in p.parents];used={sha(p) for p in old};assert len({x['sha256'] for x in files})==len(files) and all(x['sha256'] not in used for x in files)
out={'source':sel['source'],'license':'CC BY 4.0','selection_sha256':sha(ART/'sweep_guard_holdout_selection.json'),'index_sha256':index_sha,'files':files};p=DEST/'manifest.json';assert not p.exists();p.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('FETCHED',len(files),'SHA_UNIQUE',flush=True)
