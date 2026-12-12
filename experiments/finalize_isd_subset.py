"""Finalize ISD subset manifest with unique Groningen sample and verified hashes."""
import json,hashlib
from pathlib import Path
import fetch_isd_subset as f
root=Path(__file__).resolve().parents[1]; dest=root/'experiments/datasets/isd_expansion'; old=json.loads((dest/'manifest.json').read_text(encoding='utf8'))
meta=f.ARCHIVES['Groningen']; entries=f.index('Groningen',meta); seen_crc=set(); unique=[]
for e in sorted((x for x in entries if '/Noorderplantsoen/' in x['name']),key=lambda x:x['name']):
 k=(e['crc32'],e['uncompressed'])
 if k not in seen_crc:unique.append(e);seen_crc.add(k)
selected=unique[:6]; outrows=[]
for x in old['files']:
 if x['city']=='Groningen' and x['sha256'] in {r['sha256'] for r in outrows}:continue
 if x['city']=='Groningen' and x['file'].endswith('NP102.wav'):continue
 outrows.append(x)
known={x['file'] for x in outrows}
for e in selected:
 rel=e['name'].split(meta['root']+'/',1)[-1]; group=rel.split('/',1)[0] if '/' in rel else 'Noorderplantsoen'; file=f'AUDIO/{"Groningen"}/{group}/{Path(rel).name}'
 if file.replace('AUDIO/','audio/') in known:continue
 outrows.append(f.fetch('Groningen',e,meta['root']))
# Drop duplicate SHA across full set, while retaining each location's earliest representative.
uniq=[]; hashes=set()
for x in outrows:
 if x['sha256'] in hashes:continue
 hashes.add(x['sha256']);uniq.append(x)
assert len(uniq)==18 and len({x['sha256'] for x in uniq})==18
metaout={'dataset':old['dataset'],'doi':old['doi'],'record_url':old['record_url'],'license':old['license'],'selection_rule':'3 deterministic WAV files from each of four Granada site folders and 6 unique Noorderplantsoen Groningen WAV files; ZIP path/name/CRC only; duplicate content excluded','archive_metadata':old['archive_metadata'],'checksum_note':old['checksum_note'],'files':uniq}
tmp=dest/'manifest.final.json.part';tmp.write_text(json.dumps(metaout,ensure_ascii=False,indent=2)+'\n',encoding='utf8');tmp.replace(dest/'manifest.json')
print('ISD_UNIQUE_MANIFEST_OK',len(uniq),'unique stereo WAVs','groups',len({(x['city'],x['location_group']) for x in uniq}),'bytes',sum(x['bytes'] for x in uniq))
for x in uniq:print(x['city'],x['location_group'],x['file'],x['duration_seconds'],x['sha256'])
