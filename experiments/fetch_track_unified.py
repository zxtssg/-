"""Preselected new Urban World files, ZIP range CRC verification."""
from pathlib import Path
import sys,json,hashlib
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'experiments'))
import fetch_adaptive_holdout as ad
import fetch_urban_world_subset as original
ART=ROOT/'experiments/adaptive_study';D=ROOT/'experiments/datasets/urban_world_track_test'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 f=json.loads((ART/'track_unified_freeze.json').read_text(encoding='utf8'))
 for p,h in f['hashes'].items():
  if sha(ROOT/p)!=h:raise ValueError('frozen file changed '+p)
 selection=json.loads((ART/'track_unified_new_selection.json').read_text(encoding='utf8'))['files'];assert [x['id'] for x in selection]==f['independent_ids']
 index,index_sha=ad.central_index();original.DEST=D;D.mkdir(parents=True,exist_ok=True);original.INDEX={x['id']:index['binaural/'+x['upstream_name']][:3] for x in selection}
 def job(x):return original.fetch((x['id'],x['city'],x['location'],x['upstream_name']))
 with ThreadPoolExecutor(max_workers=4) as pool:files=list(pool.map(job,selection))
 old=[x for x in (ROOT/'experiments/datasets').rglob('*.wav') if D not in x.parents];used={sha(x) for x in old};seen=set()
 for x in files:
  if x['sha256'] in used or x['sha256'] in seen:raise ValueError('duplicate source '+x['id'])
  seen.add(x['sha256'])
 p=D/'manifest.json';out={'source':'https://doi.org/10.5281/zenodo.10106181','license':'CC BY 4.0','selection_sha256':sha(ART/'track_unified_new_selection.json'),'central_directory_sha256':index_sha,'old_wavs_checked':len(old),'files':files}
 if p.exists() and json.loads(p.read_text(encoding='utf8'))!=out:raise FileExistsError(p)
 p.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('NEW_URBAN_VERIFIED',len(files),'old_wavs',len(old),flush=True)
if __name__=='__main__':main()
