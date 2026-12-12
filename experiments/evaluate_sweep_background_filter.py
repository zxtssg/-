"""Post-hoc min-slope ablation on used development sites; cached candidates."""
from pathlib import Path
import json,hashlib
ROOT=Path(__file__).resolve().parents[1]; ART=ROOT/'experiments/adaptive_study'; inp=ART/'sweep_background_feature_cache.json';out=ART/'sweep_background_filter_development.json'
if out.exists():raise FileExistsError(out)
rows=json.loads(inp.read_text(encoding='utf8'))['rows']; result={}
for mode in ('original','min_abs_slope_500_hz_s'):
 data=[]
 for r in rows:
  c=[x for x in r['candidates'] if mode=='original' or abs(x['slope'])>=500][:r['available']]
  newhit=bool(r['baseline_hit'] or any(x['hit'] for x in c));newalert=bool(r['baseline_alert'] or c)
  data.append({'source':r['source'],'offset':r['offset'],'condition':r['condition'],'shape':r['shape'],'baseline_hit':r['baseline_hit'],'hit':newhit,'baseline_alert':r['baseline_alert'],'alert':newalert,'extra_count':len(c),'matching_coverage':[x['coverage'] for x in c if x['hit']]})
 chirps=[x for x in data if x['shape']=='chirp'];bg=[x for x in data if x['shape']=='background'];gain=[x for x in chirps if x['hit'] and not x['baseline_hit']]
 result[mode]={'summary':{'chirp_cases':len(chirps),'baseline_hits':sum(x['baseline_hit'] for x in chirps),'hits':sum(x['hit'] for x in chirps),'gained':len(gain),'gained_coverage50':sum(any(v>=.5 for v in x['matching_coverage']) for x in gain),'bg_cases':len(bg),'baseline_alerts':sum(x['baseline_alert'] for x in bg),'alerts':sum(x['alert'] for x in bg),'new_alerts':sum(x['alert'] and not x['baseline_alert'] for x in bg),'extra_track_cases':sum(x['extra_count']>0 for x in bg)},'rows':data}
 outrows=result[mode]['summary'];print(mode,json.dumps(outrows))
out.write_text(json.dumps({'note':'Post-hoc chosen after seeing this data. Synthetic chirp slope ~1333 Hz/s; minimum 500 Hz/s excludes slow sweeps and may generalize poorly. Same recordings and conditions correlated. No further independent validation. Baseline preserved.','cache_sha256':hashlib.sha256(inp.read_bytes()).hexdigest(),'results':result},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
