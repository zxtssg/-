import json,hashlib,zlib
from pathlib import Path
from scipy.io import wavfile
root=Path(__file__).resolve().parents[1]; d=root/'experiments/datasets/isd_expansion'; p=d/'manifest.json'; m=json.loads(p.read_text(encoding='utf8'));seen=set(); files=[]
split_by={'CarloV':'train','CampoPrincipe':'train','PlazaBibRambla':'validation','MiradorSanNicolas':'test','Noorderplantsoen':'test'}
for x in m['files']:
 f=d/x['file']; data=f.read_bytes(); sha=hashlib.sha256(data).hexdigest()
 if sha in seen:continue
 seen.add(sha)
 if f'{zlib.crc32(data):08x}'!=x['zip_crc32']:raise ValueError('CRC mismatch '+str(f))
 rate,a=wavfile.read(f)
 if a.ndim!=2 or a.shape[1]!=2:raise ValueError('not stereo '+str(f))
 group=x['location_group'];x['split']=split_by[group];x['sha256']=sha;x['sample_rate_hz']=int(rate);x['channels']=2;x['duration_seconds']=round(len(a)/rate,3);files.append(x)
assert len(files)==17 and len(seen)==17
m['selection_rule']='Selected by archive filename only: 3 first unique members from each of four Granada location folders, plus 5 unique Groningen Noorderplantsoen members. Duplicate NP102 payload excluded.'
m['split_rule']='Location-group separated: CarloV and CampoPrincipe=train (6); PlazaBibRambla=validation (3); MiradorSanNicolas and Noorderplantsoen=test (8). No location group crosses splits.'
m['files']=files;m['unique_recording_count']=len(files);m['duplicate_payloads_excluded']=1
p.write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print('MANIFEST_FINAL_OK unique=',len(files),'splits=',{s:sum(x['split']==s for x in files) for s in ('train','validation','test')},'groups=',len(set((x['city'],x['location_group']) for x in files)),'stereo=',all(x['channels']==2 for x in files),'crc_and_sha=verified')
for x in files:print(x['split'],x['city'],x['location_group'],x['file'],x['duration_seconds'],x['sha256'])
