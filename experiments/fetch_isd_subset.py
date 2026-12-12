"""Fetch a geographically grouped small subset of ISD binaural WAV ZIP members by HTTP range."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request,urlopen
import hashlib,http.client,json,struct,time,zlib
import numpy as np
from scipy.io import wavfile
ROOT=Path(__file__).resolve().parents[1]; DEST=ROOT/'experiments/datasets/isd_expansion'; AUDIO=DEST/'audio'; AUDIO.mkdir(parents=True,exist_ok=True)
RECORD=10639661
ARCHIVES={'Granada':{'name':'WAV_Granada_1.zip','size':1018599046,'md5':'9d660bbfe7ff9396f0c6e3f51aa374b4','root':'Grenada WAV Files'},'Groningen':{'name':'WAV_Groningen_1.zip','size':153949186,'md5':'611c0271f523f335bdff3a9326059052','root':'WAV_Groningen_1'}}
def get(url,a,b,size):
 # Keep each request small enough to survive the course-network proxy; assemble
 # the ZIP member range only after every exact Content-Range has been checked.
 chunks=[]; cursor=a; chunk_size=1024*1024
 while cursor<=b:
  stop=min(b,cursor+chunk_size-1); expected=f'bytes {cursor}-{stop}/{size}'
  for n in range(8):
   try:
    req=Request(url,headers={'Range':f'bytes={cursor}-{stop}','User-Agent':'other-clue-course/1.0'})
    with urlopen(req,timeout=60) as r:
     if r.status!=206 or r.headers.get('Content-Range')!=expected:raise IOError('incorrect range response')
     data=r.read()
    if len(data)!=stop-cursor+1:raise IOError(f'incomplete range {len(data)} expected {stop-cursor+1}')
    chunks.append(data);cursor=stop+1;break
   except Exception as e:
    if n==7:raise
    print('RANGE_RETRY',cursor,type(e).__name__,str(e)[:90],flush=True);time.sleep(min(n+1,8))
 return b''.join(chunks)
def index(city,meta):
 url=f"https://zenodo.org/api/records/{RECORD}/files/{meta['name']}/content"; size=meta['size']; tail=get(url,size-65536,size-1,size); p=tail.rfind(b'PK\x05\x06')
 sig,disk,cdisk,n1,n,L,off,comment=struct.unpack_from('<4s4H2IH',tail,p)
 start=size-65536
 if sig!=b'PK\x05\x06' or disk or cdisk or n1!=n or off<start:raise ValueError('unsupported ZIP layout '+city)
 cd=tail[off-start:off-start+L];pos=0;entries=[]
 for _ in range(n):
  v=struct.unpack_from('<4s6H3I5H2I',cd,pos); nl,xl,cl=v[10:13]; name=cd[pos+46:pos+46+nl].decode('utf8');pos+=46+nl+xl+cl
  if name.lower().endswith('.wav') and v[4]==8 and not(v[3]&1): entries.append({'name':name,'offset':v[16],'compressed':v[8],'crc32':format(v[7],'08x'),'uncompressed':v[9],'method':v[4]})
 if pos!=len(cd):raise ValueError('central directory mismatch')
 meta['url']=url;meta['central_directory_sha256']=hashlib.sha256(cd).hexdigest()
 return entries

def fetch(city,entry,root):
 rel=entry['name'].split(root+'/',1)[-1]; group=rel.split('/',1)[0] if '/' in rel else 'Noorderplantsoen'; fname=Path(rel).name
 out=AUDIO/city/group/fname;out.parent.mkdir(parents=True,exist_ok=True)
 if out.exists():
  data=out.read_bytes()
  if len(data)==entry['uncompressed'] and f'{zlib.crc32(data):08x}'==entry['crc32']:
   rate,samples=wavfile.read(out)
   if samples.ndim==2 and samples.shape[1]==2:return record(city,group,entry,out,rate,samples)
  raise FileExistsError('Existing WAV does not match ZIP entry: '+str(out))
 start=entry['offset'];end=start+30+4096+entry['compressed']-1;raw=get(ARCHIVES[city]['url'],start,end,ARCHIVES[city]['size'])
 h=struct.unpack_from('<IHHHHHIIIHH',raw)
 if h[0]!=0x04034b50 or h[3]!=8 or h[2]&1:raise ValueError('unexpected ZIP local header')
 nl,xl=h[-2:]; localname=raw[30:30+nl].decode('utf8'); off=30+nl+xl
 if localname!=entry['name'] or off+entry['compressed']>len(raw):raise ValueError('member header mismatch')
 data=zlib.decompress(raw[off:off+entry['compressed']],-15)
 if len(data)!=entry['uncompressed'] or f'{zlib.crc32(data):08x}'!=entry['crc32']:raise ValueError('member CRC mismatch')
 tmp=out.with_suffix(out.suffix+'.part');tmp.write_bytes(data);tmp.replace(out)
 rate,samples=wavfile.read(out)
 if samples.ndim!=2 or samples.shape[1]!=2:raise ValueError(f'not stereo: {samples.shape}')
 return record(city,group,entry,out,rate,samples)
def record(city,group,e,out,rate,samples):
 return {'city':city,'location_group':group,'archive_member':e['name'],'file':str(out.relative_to(DEST)).replace('\\','/'),'bytes':out.stat().st_size,'sample_rate_hz':int(rate),'channels':int(samples.shape[1]),'duration_seconds':round(len(samples)/rate,3),'dtype':str(samples.dtype),'zip_crc32':e['crc32'],'sha256':hashlib.sha256(out.read_bytes()).hexdigest()}
def main():
 catalog={c:index(c,m) for c,m in ARCHIVES.items()}; choices=[]
 # balanced location groups, deterministic names, 3 recordings per Granada site
 for group in ('CarloV','PlazaBibRambla','CampoPrincipe','MiradorSanNicolas'):
  found=[e for e in catalog['Granada'] if f'/{group}/' in e['name']]
  choices += [('Granada',e,ARCHIVES['Granada']['root']) for e in sorted(found,key=lambda x:x['name'])[:3]]
 g=[e for e in catalog['Groningen'] if '/Noorderplantsoen/' in e['name']]
 # The upstream archive includes a duplicate NP102 / NP102.1 payload.
 # Deduplicate by the ZIP's uncompressed CRC and size before choosing samples.
 unique=[]; seen=set()
 for e in sorted(g,key=lambda x:x['name']):
  key=(e['crc32'],e['uncompressed'])
  if key not in seen: unique.append(e);seen.add(key)
 choices += [('Groningen',e,ARCHIVES['Groningen']['root']) for e in unique[:6]]
 print('SELECTED',len(choices),'by_city',{'Granada':12,'Groningen':6},'groups=4+1',flush=True)
 with ThreadPoolExecutor(max_workers=3) as ex: rows=list(ex.map(lambda z:fetch(*z),choices))
 payload={'dataset':'International Soundscape Database v1.0.1-alpha','doi':'10.5281/zenodo.10639661','record_url':'https://zenodo.org/records/10639661','license':'CC BY 4.0','selection_rule':'first 3 deterministic WAV filenames per each of 4 Granada locations; first 6 Groningen Noorderplantsoen WAV filenames; selected by ZIP path/name only','archive_metadata':{c:{'archive':m['name'],'expected_full_archive_md5':m['md5'],'archive_size_bytes':m['size'],'central_directory_sha256':m['central_directory_sha256']} for c,m in ARCHIVES.items()},'checksum_note':'Only ZIP members downloaded; each member deflate-decoded, length/CRC32 validated against ZIP directory, then SHA-256 recorded. Full archive MD5 intentionally not claimed.','files':rows}
 out=DEST/'manifest.json';out.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print('ISD_SAMPLE_EXPANSION_OK',len(rows),'stereo recordings','groups',len(set((x['city'],x['location_group']) for x in rows)),'total_bytes',sum(x['bytes'] for x in rows),flush=True)
 for r in rows:print(r['city'],r['location_group'],r['archive_member'],r['duration_seconds'],'s',r['channels'],'ch',r['sha256'],flush=True)
if __name__=='__main__':main()
