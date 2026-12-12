from pathlib import Path
import sys,json,hashlib
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'experiments'))
import fetch_adaptive_holdout as ad, fetch_urban_world_subset as src
ART=ROOT/'experiments/adaptive_study'; DEST=ROOT/'experiments/datasets/urban_world_guard_holdout'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
f=json.loads((ART/'sweep_guard_holdout_freeze.json').read_text(encoding='utf8'))
for p,h in f['hashes'].items():assert sha(ROOT/p)==h
sel=json.loads((ART/'sweep_guard_holdout_selection.json').read_text(encoding='utf8'));assert sel['freeze_sha256']==sha(ART/'sweep_guard_holdout_freeze.json')
index,index_sha=ad.central_index();DEST.mkdir(exist_ok=True);src.DEST=DEST;src.INDEX={x['id']:index['binaural/'+x['upstream_name']][:3] for x in sel['files']}
with ThreadPoolExecutor(max_workers=7) as pool:files=list(pool.map(src.fetch,[(x['id'],x['city'],x['location'],x['upstream_name']) for x in sel['files']]))
old=[p for p in (ROOT/'experiments/datasets').rglob('*.wav') if DEST not in p.parents];used={sha(p) for p in old};assert len({x['sha256'] for x in files})==len(files) and all(x['sha256'] not in used for x in files)
out={'source':sel['source'],'license':'CC BY 4.0','selection_sha256':sha(ART/'sweep_guard_holdout_selection.json'),'index_sha256':index_sha,'files':files};p=DEST/'manifest.json'
if p.exists():raise FileExistsError(p)
p.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('FETCHED',len(files),'SHA_UNIQUE',flush=True)


