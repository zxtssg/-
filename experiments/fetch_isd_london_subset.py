"""Range-fetch 25 unique ISD London binaural WAVs from five separate location groups."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request,urlopen
import hashlib,http.client,json,struct,time,zlib
import numpy as np
from scipy.io import wavfile
ROOT=Path(__file__).resolve().parents[1];DEST=ROOT/'experiments/datasets/isd_expansion';AUDIO=DEST/'audio';RECORD=10639661
ARCHIVES={'WAV_London_1.zip':{'size':2274243186,'md5':'52ceed608224aec2c96efe059a71f26a'},'WAV_London_2.zip':{'size':1950665914,'md5':'290d7fb69b0489d90d5cd30ee2ee7ab9'},'WAV_London_3.zip':{'size':1799362402,'md5':'f962094bb0fa949eae6dd8b950eac428'},'WAV_London_4.zip':{'size':1732482490,'md5':'b9b1073b2d2deb0c2a531613b6bcdfad'}}
SITE_ARCHIVE={'MarchmontGarden':'WAV_London_1.zip','CamdenTown':'WAV_London_1.zip','RegentsParkFields':'WAV_London_2.zip','RussellSq':'WAV_London_3.zip','TateModern':'WAV_London_4.zip'}
SPLIT={'MarchmontGarden':'train','CamdenTown':'train','RegentsParkFields':'validation','RussellSq':'test','TateModern':'test'}
def get(url,a,b,size):
 data=[];cursor=a
 while cursor<=b:
  stop=min(b,cursor+1024*1024-1);expected=f'bytes {cursor}-{stop}/{size}'
  for n in range(8):
   try:
    req=Request(url,headers={'Range':f'bytes={cursor}-{stop}','User-Agent':'other-clue-course/1.0'})
    with urlopen(req,timeout=60) as r:
     if r.status!=206 or r.headers.get('Content-Range')!=expected:raise IOError('incorrect content-range')
     part=r.read()
    if len(part)!=stop-cursor+1:raise IOError(f'incomplete {len(part)}')
    data.append(part);cursor=stop+1;break
   except Exception as e:
    if n==7:raise
    print('RETRY',cursor,type(e).__name__,str(e)[:80],flush=True);time.sleep(min(2+n,8))
 return b''.join(data)
def index(name,meta):
 url=f'https://zenodo.org/api/records/{RECORD}/files/{name}/content';size=meta['size'];tail=get(url,size-65536,size-1,size);p=tail.rfind(b'PK\x05\x06');v=struct.unpack_from('<4s4H2IH',tail,p);start=size-65536;off=v[6];L=v[5]
 if v[0]!=b'PK\x05\x06' or off<start:raise ValueError('unsupported archive end record')
 cd=tail[off-start:off-start+L];pos=0;entries=[]
 for _ in range(v[4]):
  a=struct.unpack_from('<4s6H3I5H2I',cd,pos);nl,xl,cl=a[10:13];member=cd[pos+46:pos+46+nl].decode('utf8');pos+=46+nl+xl+cl
  if member.lower().endswith('.wav') and a[4]==8 and not(a[3]&1):entries.append({'member':member,'offset':a[16],'compressed':a[8],'crc':format(a[7],'08x'),'size':a[9]})
 if pos!=len(cd):raise ValueError('central directory size mismatch')
 meta.update({'url':url,'central_directory_sha256':hashlib.sha256(cd).hexdigest()});return entries
def download(name,site,e):
 rel=e['member'].split(site+'/',1)[-1];out=AUDIO/'London'/site/Path(rel).name;out.parent.mkdir(parents=True,exist_ok=True)
 if out.exists():
  b=out.read_bytes()
  if len(b)==e['size'] and f'{zlib.crc32(b):08x}'==e['crc']:
   rate,a=wavfile.read(out);return rec(site,name,e,out,rate,a)
  raise FileExistsError('existing mismatch '+str(out))
 meta=ARCHIVES[name];start=e['offset'];end=start+30+4096+e['compressed']-1;raw=get(meta['url'],start,end,meta['size']);h=struct.unpack_from('<IHHHHHIIIHH',raw);nl,xl=h[-2:]
 if h[0]!=0x04034b50 or h[3]!=8 or h[2]&1:raise ValueError('bad member local header')
 if raw[30:30+nl].decode('utf8')!=e['member']:raise ValueError('member path mismatch')
 off=30+nl+xl;b=zlib.decompress(raw[off:off+e['compressed']],-15)
 if len(b)!=e['size'] or f'{zlib.crc32(b):08x}'!=e['crc']:raise ValueError('CRC mismatch '+e['member'])
 tmp=out.with_suffix('.wav.part');tmp.write_bytes(b);tmp.replace(out);rate,a=wavfile.read(out)
 if a.ndim!=2 or a.shape[1]!=2:raise ValueError('not stereo '+e['member'])
 return rec(site,name,e,out,rate,a)
def rec(site,name,e,out,rate,a):return {'city':'London','location_group':site,'archive':name,'archive_member':e['member'],'file':str(out.relative_to(DEST)).replace('\\','/'),'bytes':out.stat().st_size,'sample_rate_hz':int(rate),'channels':int(a.shape[1]),'duration_seconds':round(len(a)/rate,3),'dtype':str(a.dtype),'zip_crc32':e['crc'],'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'split':SPLIT[site]}
def main():
 api=json.load(urlopen(f'https://zenodo.org/api/records/{RECORD}'));api_files={x['key']:x for x in api['files']};allidx={}
 for name,cfg in ARCHIVES.items():
  f=api_files[name];assert f['size']==cfg['size'] and f['checksum'].endswith(cfg['md5']);allidx[name]=index(name,cfg)
 choices=[]
 for site,archive in SITE_ARCHIVE.items():
  entries=[e for e in allidx[archive] if f'/{site}/' in e['member']];seen=set();unique=[]
  for e in sorted(entries,key=lambda x:x['member']):
   k=(e['crc'],e['size'])
   if k not in seen:unique.append(e);seen.add(k)
  if len(unique)<5:raise ValueError('not enough unique WAVs '+site)
  choices.extend((archive,site,e) for e in unique[:5])
 print('LONDON_SELECTION',len(choices),'groups',len(SITE_ARCHIVE),flush=True)
 with ThreadPoolExecutor(max_workers=3) as pool:new=list(pool.map(lambda z:download(*z),choices))
 old=json.loads((DEST/'manifest.json').read_text(encoding='utf8'));known={x['sha256'] for x in old['files']};new=[x for x in new if x['sha256'] not in known]
 files=old['files']+new
 payload={**old,'files':files,'unique_recording_count':len(files),'selection_rule':old['selection_rule']+'; plus five unique WAVs per each of five London site folders selected deterministically by member name','split_rule':old['split_rule']+'; London MarchmontGarden and CamdenTown=train; RegentsParkFields=validation; RussellSq and TateModern=test. No site crosses splits.','archive_metadata':{**old['archive_metadata'],**{k:{'archive':k,'expected_full_archive_md5':v['md5'],'archive_size_bytes':v['size'],'central_directory_sha256':v['central_directory_sha256']} for k,v in ARCHIVES.items()}}}
 p=DEST/'manifest.json';tmp=p.with_suffix('.json.part');tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf8');tmp.replace(p)
 print('ISD_EXPANSION_OK total=',len(files),'new=',len(new),'locations=',len(set((x['city'],x['location_group']) for x in files)),'splits=',{s:sum(x['split']==s for x in files) for s in ('train','validation','test')},'bytes=',sum(x['bytes'] for x in files),flush=True)
if __name__=='__main__':main()
