"""Fixed zero-margin filter on the previously emitted deduplicated paths."""
from concurrent.futures import ProcessPoolExecutor
import json
import numpy as np
import audit_weak_path as a
import check_weak_path_dedup as d
import weak_path_oracle as w

original_choose = d.choose

def passes(c, ev):
    z = np.sum(ev[w.CH.index(c['channel']), c['fi'], c['ti']+w.K])/w.DEN
    return bool(c['score'] > float(z))

def filtered_choose(f,t,ev,before):
    return [c for c in original_choose(f,t,ev,before) if passes(c,ev)]

# On Windows each spawned child imports this module; both workers and parent use the filter.
d.choose = filtered_choose

def main():
    a.verify()
    prior = a.read(a.OUT/'dedup_check.json')
    assert prior['audit_summary_sha256'] == a.sha(a.OUT/'summary.json')
    items = a.read(a.DATA/a.SETS[-1]/'manifest.json')['files']
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows = [r for batch in pool.map(d.case_site,items) for r in batch]
    bg,_ = d.background()
    key=lambda x:(x['source'],x['offset'],x['condition'],x['shape'],x['speed'],x['direction'])
    old={key(x):x for x in prior['rows']}
    assert len(rows)==len(old)==540
    results={}
    for sh in ('chirp','tone','pulse_train'):
        pairs=[(r,old[key(r)]) for r in rows if r['shape']==sh]
        assert all(r['base_hit']==o['base_hit'] and r['base_alerts']==o['base_alerts'] for r,o in pairs)
        assert all(r['merged_alerts']<=o['merged_alerts'] and (not r['merged_hit'] or o['merged_hit']) for r,o in pairs)
        results[sh]=dict(cases=len(pairs),base_hits=sum(r['base_hit'] for r,o in pairs),
            dedup_hits=sum(o['merged_hit'] for r,o in pairs),filtered_hits=sum(r['merged_hit'] for r,o in pairs),
            hits_lost=sum(o['merged_hit'] and not r['merged_hit'] for r,o in pairs),
            base_alerts=sum(r['base_alerts'] for r,o in pairs),dedup_alerts=sum(o['merged_alerts'] for r,o in pairs),
            filtered_alerts=sum(r['merged_alerts'] for r,o in pairs))
    oldbg={r['source']:r for r in prior['recordings']}
    assert len(bg)==len(oldbg)==21
    assert all(r['base']==oldbg[r['source']]['base'] and r['merged']<=oldbg[r['source']]['merged'] for r in bg)
    hours=sum(r['seconds'] for r in bg)/3600
    results['background']=dict(recordings=len(bg),hours=hours,base=sum(r['base'] for r in bg),
        dedup=sum(oldbg[r['source']]['merged'] for r in bg),filtered=sum(r['merged'] for r in bg))
    success=(results['background']['filtered']<=results['background']['base']
        and results['chirp']['filtered_hits']>=results['chirp']['dedup_hits']
        and all(results[s]['filtered_hits']>=results[s]['dedup_hits'] for s in ('tone','pulse_train')))
    payload=dict(protocol_sha256=a.sha(a.ROOT/'experiments/CONSTANT_COMPETITION_PROTOCOL.md'),
                 dedup_sha256=a.sha(a.OUT/'dedup_check.json'),results=results,success=success,
                 rows=rows,recordings=bg)
    a.save(a.OUT/'constant_competition.json',payload)
    print(json.dumps(results,ensure_ascii=False), 'SUCCESS',success,flush=True)

if __name__=='__main__':
    main()
