"""Exploratory validation-only replay of frozen rankers on cached candidate features."""
from pathlib import Path
import json
import numpy as np
from scipy.special import expit

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / 'experiments/adaptive_study'
cache = json.loads((ART / 'isd_weak_train_validation.json').read_text(encoding='utf8'))
base = json.loads((ART / 'model.json').read_text(encoding='utf8'))
model = cache['temporal_model']
cut_a, cut_b = cache['baseline_threshold'], cache['temporal_threshold']
rows = [r for r in cache['details'] if r['split'] == 'validation']
names = base['features']
selected = {s: [] for s in ('tone', 'pulse_train', 'chirp')}
counts = {s: {'cases': 0, 'pool': 0, 'base': 0, 'temporal': 0, 'union_top3': 0} for s in (*selected, 'background')}
paired = {s: {'gained': 0, 'lost': 0} for s in selected}
for r in rows:
    x = np.asarray(r['features'], dtype=float)
    if not len(x):
        continue
    a = np.asarray(r['base_scores'])
    b = expit(((x-np.asarray(model['mean']))/np.asarray(model['scale'])) @ np.asarray(model['weights'])+model['bias'])
    # Normalized distance above each fixed threshold; choose at most 3 candidates.
    margin = np.maximum((a-cut_a)/(1-cut_a), (b-cut_b)/(1-cut_b))
    ia, ib, iu = (np.argsort(-z)[:3] for z in (a,b,margin))
    label = np.asarray(r['labels'],dtype=bool)
    shape = r['shape']; c = counts[shape]; c['cases'] += 1
    c['pool'] += int(label.any())
    if shape == 'background':
        ha = bool(np.any(a[ia]>cut_a)); hb = bool(np.any(b[ib]>cut_b)); hu = bool(np.any(margin[iu]>0))
    else:
        ha = bool(np.any(label[ia] & (a[ia]>cut_a)))
        hb = bool(np.any(label[ib] & (b[ib]>cut_b)))
        hu = bool(np.any(label[iu] & (margin[iu]>0)))
        paired[shape]['gained'] += int(hu and not ha); paired[shape]['lost'] += int(ha and not hu)
        hit = np.flatnonzero(label)
        if len(hit):
            i = hit[np.argmax(a[hit])]
            contribution = ((x[i,:8]-np.asarray(base['mean'])) / np.asarray(base['scale'])) * np.asarray(base['weights'])
            selected[shape].append({'score': float(a[i]), 'features': x[i,:8].tolist(), 'contributions': contribution.tolist()})
    c['base'] += int(ha); c['temporal'] += int(hb); c['union_top3'] += int(hu)
stats = {}
for shape, values in selected.items():
    stats[shape] = {'positive_cases':len(values), 'median_best_positive_score':float(np.median([v['score'] for v in values])),
                    'median_contributions':dict(zip(names,np.median([v['contributions'] for v in values],axis=0).tolist())),
                    'median_features':dict(zip(names,np.median([v['features'] for v in values],axis=0).tolist()))}
result={'note':'Exploratory repeated validation, not independent confirmation. No test audio/results accessed. Original candidate pool, thresholds and models frozen; fused margin comparison is exploratory.',
        'thresholds':{'base':cut_a,'temporal':cut_b},'cases':counts,'paired':paired,'positive_candidate_diagnostics':stats}
out=ART/'isd_ranker_union_diagnosis.json'
if out.exists(): raise FileExistsError(out)
out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(json.dumps(result,ensure_ascii=False,indent=2))
print('RANKER_DIAGNOSIS_OK')
