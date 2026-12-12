"""Offline replay. Call with cases, backgrounds, or summarize. No model training or serving."""
import argparse
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'experiments'), str(ROOT/'backend')]
import diagnose_track_hits_and_background as helper
import isd_weak_train_validation as tr
import stereo_locator_adaptive as det
import weak_path_oracle as w
from evaluate_sweep_channel import extract
from evaluate_sweep_second_stage import CUT, predict
from evaluate_sweep_snr import generate
from evaluate_sweep_speeds import coverage
from evaluate_sweep_two_branch import strict
from generate_ihta_low_alert_cases import audio_from_file
from sweep_guard_allocation import allocate_guard
from sweep_two_branch import branch_score

ART = ROOT/'experiments/adaptive_study'
DATA = ROOT/'experiments/datasets'
SETS = ('urban_world_track_test', 'urban_world_sweep_holdout', 'urban_world_guard_holdout')
OUT = ART/'weak_path_audit_v1'
read = lambda p: json.loads(p.read_text(encoding='utf8'))
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
CAL = read(ART/'weak_path_accumulator_calibration.json')
CUT_PATH = CAL['threshold']
CUTS = (70., 75., CUT_PATH, 82., 85.)
BASE = read(ART/'sweep_independent_freeze.json')
MODEL = read(ART/'sweep_second_stage_comparison.json')
PROTOCOL = ROOT/'experiments/WEAK_PATH_AUDIT_PROTOCOL.md'


def save(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':'))+'\n', encoding='utf8')
    tmp.replace(p)


def verify():
    guard = read(ART/'sweep_guard_holdout_freeze.json')
    for path, h in {**BASE['hashes'], **guard['hashes']}.items():
        assert sha(ROOT/path) == h, path
    assert sha(ROOT/'experiments/sweep_path_accumulator.py') == CAL['accumulator_sha256']
    prior = read(ART/'weak_path_accumulator_development.json')
    assert prior['manifest_sha256'] == sha(DATA/SETS[-1]/'manifest.json')
    assert prior['model_sha256'] == sha(ART/'sweep_second_stage_comparison.json')
    assert prior['guard_freeze_sha256'] == sha(ART/'sweep_guard_holdout_freeze.json')
    return prior


def guard(raw):
    tracks = extract(raw)
    ls = det.candidate_lists(raw, profile='sensitive', limit=24)
    pool = det.pool(ls['original'], ls['adjusted'], max_candidates=48)
    scores = tr.ranker.scores(pool, tr.BASE)
    old = [pool[i] for i in sorted(range(len(scores)),key=lambda i:scores[i],reverse=True)[:3]
           if scores[i]>tr.BASE_CUT]
    initial = [c for c in tracks[:3] if c['score']>BASE['old_track_threshold']][:3-len(old)]
    used = {id(c) for c in initial}
    sweep = []
    for c in tracks:
        if id(c) in used:
            continue
        b, v = branch_score(c)
        if b and v>CUT[b] and predict(MODEL['model'],c)>MODEL['threshold_logit']:
            sweep.append((v/CUT[b], c))
    sweep.sort(key=lambda x:x[0], reverse=True)
    return allocate_guard([('old',c) for c in old] + [('track',c) for c in initial],
                          [c for _,c in sweep])[1]


def paired_pcm(x, start, ch, speed, direction, truth, condition, wave):
    # Regenerate the common mixture scale, do not subtract a separately peak-normalized WAV.
    t = np.arange(len(x))/w.RATE
    u = np.clip(t-start,0,.9)
    env = np.clip(np.minimum((t-start)/.06,(start+.9-t)/.06),0,1)
    a,b = int(start*w.RATE),int((start+.9)*w.RATE)
    temp = env*np.sin(2*np.pi*(truth['frequency_start_hz']*u+.5*direction*speed*u**2))
    amp = np.sqrt(np.mean(x[a:b,ch]**2))*10**(-25/20)/np.sqrt(np.mean(temp[a:b]**2))
    y = x.copy()
    y[:,ch] += amp*temp
    scale = .95/max(float(np.max(abs(x))),float(np.max(abs(y))),1e-12)
    gain = np.array([.55 if condition=='left_055' else 1., .55 if condition=='right_055' else 1.])
    encode = lambda v:(np.clip(v*scale*gain, -.98,.98)*32767).astype('<i2')
    assert np.array_equal(encode(y),wave*32768), 'common PCM replay drift'
    return encode(x)


def local_snr(z_sig, z_bg, f, t, truth, ch):
    # STFT is linear. z_sig-z_bg is the STFT of the PCM injection component.
    it = np.flatnonzero((t>=truth['start']) & (t<=truth['end']))
    path = np.rint((w.expected(truth,t[it])-f[0])/w.DF).astype(int)
    bins = path[:,None]+np.arange(-1,2)
    noise = z_bg[ch,bins,it[:,None]]
    clean = z_sig[ch,bins,it[:,None]]-noise
    return float(10*np.log10((np.sum(abs(clean)**2)+1e-30)/(np.sum(abs(noise)**2)+1e-30)))


def hit(entries, q):
    return any(kind!='old' and strict(c,q) for kind,c in entries)


def added(top, slots, cut=CUT_PATH):
    return [c for c in top if c['score']>cut][:slots]


def entry_category(strict_hit, covered, partial, background):
    if strict_hit:
        return 'repeat_strict' if covered else 'first_strict'
    if partial:
        return 'partial'
    return 'paired_background' if background else 'other'


def replay_site(site):
    prior = verify()
    helper.DATA = DATA/SETS[-1]
    manifest = read(helper.DATA/'manifest.json')['files']
    rows, comparisons = [], []
    for item in (i for i in manifest if i['id']==site):
        source = item['id']
        for off in (0,9,18):
            clip,digest,freq,start,ch = helper.get_case(item,off)
            for cond in tr.COND:
                relevant = [r for r in prior['rows'] if (r['source'],r['offset'],r['condition'])==(source,off,cond)]
                # Same underlying time window at all three channel gains; hash encoded no-injection audio too.
                _, bg_raw, _ = tr.build(clip,digest,off,'tone',cond,freq,start,ch)
                bg_wave,_ = det.read_audio(bg_raw)
                f,t,bz = w.spectrum(bg_wave)
                btop,_ = w.bank(w.whiten(bz),f,t)
                gb = guard(bg_raw)
                ba = added(btop,3-len(gb))
                pr = next(r for r in relevant if r['shape']=='background')
                assert (len(gb),len(gb)+len(ba))==(pr['before_alerts'],pr['after_alerts'])
                comparisons.append(dict(source=source,offset=off,condition=cond,pcm_sha256=hashlib.sha256(bg_raw).hexdigest(),
                                        before=len(gb),after=len(gb)+len(ba)))
                cache = {}
                for r in (r for r in relevant if r['shape']=='chirp'):
                    speed, direction = r['speed'],r['direction']
                    raw,q = generate(clip,cond,freq,start,ch,speed,direction,-25.)
                    wave,_ = det.read_audio(raw)
                    pcm = paired_pcm(clip,start,ch,speed,direction,q,cond,wave)
                    key = hashlib.sha256(pcm.tobytes()).hexdigest()
                    if key not in cache:
                        _,_,bz = w.spectrum(pcm.astype(np.float64)/32768)
                        cache[key] = dict(z=bz, ev=w.whiten(bz), top=None)
                    paired = cache[key]
                    f,t,z = w.spectrum(wave)
                    ev = w.whiten(z)
                    top,best = w.bank(ev,f,t,q)
                    o = w.oracle(ev[ch],f,t,q)
                    before = guard(raw)
                    slots = 3-len(before)
                    new = added(top,slots)
                    after = before+[('path',c) for c in new]
                    b_hit, a_hit = hit(before,q), hit(after,q)
                    observed = (len(before),len(after),b_hit,a_hit)
                    assert observed == tuple(r[k] for k in ('before_alerts','after_alerts','before_sweep_hit','after_sweep_hit')), (r, observed)
                    group = None if a_hit else w.label(o,best,CUT_PATH)
                    trace = dict(source=source,site=item['location'],offset=off,condition=cond,speed=speed,
                                 direction=direction,truth=q,paired_bg_pcm_sha256=key,
                                 local_snr_db=local_snr(z,paired['z'],f,t,q,ch),oracle=o,
                                 highest_strict_at_stage={k:w.brief(c) for k,c in best.items()},
                                 before_hit=b_hit,after_hit=a_hit,before_alerts=len(before),after_alerts=len(after),
                                 miss_group=group,top=[dict(**w.brief(c),strict=strict(c,q)) for c in top],
                                 additions=[],shift_controls={})
                    covered = b_hit
                    for c in new:
                        if paired['top'] is None:
                            paired['top'] = w.bank(paired['ev'],f,t)[0]
                        bases = c['fi'] + np.array(w.shifts(c['slope_hz_s']))
                        vals = paired['ev'][w.CH.index(c['channel']),bases,c['ti']+w.K]
                        eq = np.cumsum(vals,dtype=np.float32)[-1:].copy()
                        eq /= w.DEN
                        same = [b for b in paired['top'] if w.same_line(c,b)]
                        bg_cut = float(eq[0])>CUT_PATH or any(b['score']>CUT_PATH for b in same)
                        cov = coverage(c,q,True)[1]
                        strict_ok = strict(c,q)
                        cat = entry_category(strict_ok,covered,cov>=.2,bg_cut)
                        trace['additions'].append(dict(**w.brief(c),category=cat,strict=strict_ok,
                            truth_coverage=cov,background_same_line_score=float(eq[0]),background_over_cut=bg_cut,
                            paired_top3_match=bool(same),paired_top3_match_over_cut=any(b['score']>CUT_PATH for b in same),
                            overlaps_existing_track=any(k!='old' and w.same_line(c,b) for k,b in before),
                            **w.supported(ev,z,c)))
                        covered = covered or strict_ok
                    for shift,fake in w.shifted_truths(q):
                        trace['shift_controls'][shift] = [hit(before,fake),hit(after,fake)]
                    rows.append(trace)
        print('CASE_REPLAY',source,len(rows),flush=True)
    return rows,comparisons


def audit_cases(workers=1):
    verify()
    items = read(DATA/SETS[-1]/'manifest.json')['files']
    sites = [x['id'] for x in items]
    if workers == 1:
        parts = list(map(replay_site,sites))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            parts = list(pool.map(replay_site, sites))
    rows = [r for rr,cc in parts for r in rr]
    comparisons = [r for rr,cc in parts for r in cc]
    assert (len(rows),sum(not r['after_hit'] for r in rows),sum(len(r['additions']) for r in rows),len(comparisons)) == (432,207,96,54)
    save(OUT/'case_replay.json',dict(protocol_sha256=sha(PROTOCOL),archive_sha256=sha(ART/'weak_path_accumulator_development.json'),
                                     background_checks=comparisons,rows=rows))


def windows(seconds):
    starts = list(range(0, int(seconds)-8+1, 8))
    if not starts or seconds < 8:
        raise ValueError('expected at least 8 seconds')
    if starts[-1]+8 < seconds:
        starts.append(seconds-8)
    edges = [0.] + [(a+b)/2+4 for a,b in zip(starts,starts[1:])] + [seconds]
    return list(zip(starts,edges,edges[1:]))


def scan_background():
    verify()
    seen = set()
    rows = []
    for ds in SETS:
        for item in read(DATA/ds/'manifest.json')['files']:
            p = DATA/ds/item['file']
            digest = sha(p)
            assert digest == item['sha256']
            if digest in seen:
                continue
            seen.add(digest)
            audio = audio_from_file(p)
            seconds = len(audio)/w.RATE
            counts = Counter()
            blocks = []
            for off,lo,hi in windows(seconds):
                a = int(round(off*w.RATE))
                clip = audio[a:a+8*w.RATE]
                pcm = (np.clip(clip*(.95/max(abs(clip).max(),1e-12)),-.98,.98)*32767).astype('<i2')
                raw = tr.wav_bytes(pcm)
                before = guard(raw)
                f,t,z = w.spectrum(pcm.astype(np.float64)/32768)
                top,_ = w.bank(w.whiten(z),f,t)
                own = lambda c:lo <= off+(c['start']+c['end'])/2 < hi
                base_n = sum(own(c) for _,c in before)
                counts['before'] += base_n
                for cut in CUTS:
                    counts[str(cut)] += base_n+sum(own(c) for c in added(top,3-len(before),cut))
                blocks.append(dict(offset=off,owned=[lo,hi],existing_slots_used=len(before),base_owned=base_n,
                                   path_candidates=[dict(**w.brief(c),owned=bool(own(c))) for c in top]))
            rows.append(dict(dataset=ds,source=item['id'],city=item.get('city'),site=item.get('location'),
                             sha256=digest,seconds=seconds,counts=dict(counts),blocks=blocks))
            print('FULL_BACKGROUND',item['id'],seconds,dict(counts),flush=True)
    save(OUT/'background_replay.json',dict(protocol_sha256=sha(PROTOCOL),rows=rows))


def quant(v):
    return dict(median=float(np.median(v)),p90=float(np.percentile(v,90)))


def summarize():
    c = read(OUT/'case_replay.json')
    bg = read(OUT/'background_replay.json')
    assert c['protocol_sha256'] == bg['protocol_sha256'] == sha(PROTOCOL)
    rows, backgrounds = c['rows'], bg['rows']
    misses = [r for r in rows if not r['after_hit']]
    alerts = [a for r in rows for a in r['additions']]
    groups = Counter(r['miss_group'] for r in misses)
    categories = Counter(a['category'] for a in alerts)
    assert sum(groups.values())==207 and sum(categories.values())==96 and categories['first_strict']==14
    out = dict(protocol_sha256=sha(PROTOCOL),inputs={p.name:sha(p) for p in (OUT/'case_replay.json',OUT/'background_replay.json')},
               n_cases=len(rows),n_misses=len(misses),n_added_alerts=len(alerts),threshold=CUT_PATH,
               groups=dict(groups),classes={k:sum(n for g,n in groups.items() if g.startswith(k)) for k in 'ABC'},
               oracle_over_cut=sum(r['oracle']['true_score']>CUT_PATH for r in misses),
               anchored_over_cut=sum(r['oracle']['anchored_grid_score']>CUT_PATH for r in misses),
               categories=dict(categories),paired_same_geometry_over=sum(a['background_over_cut'] for a in alerts),
               paired_geometry_in_top3=sum(a['paired_top3_match'] for a in alerts),
               strict_added_alerts=sum(a['strict'] for a in alerts),
               added_on_already_hit_cases=sum(len(r['additions']) for r in rows if r['before_hit']),
               background_checks=len(c['background_checks']), distinct_bg_pcm=len({r['pcm_sha256'] for r in c['background_checks']}),
               source_windows=len({(r['source'],r['offset']) for r in c['background_checks']}))
    out['calibration'] = {}
    train = [x for x in read(DATA/'isd_expansion/manifest.json')['files'] if x['split']=='train']
    keys = [(x['file'],off,cond) for x in train for off in (0,9,18) for cond in tr.COND]
    assert len(keys)==len(CAL['scores'])==144
    candidates = sorted(zip(CAL['scores'],keys),reverse=True)
    highest,rec = candidates[0]
    next_rec = next((val,k) for val,k in candidates if k[0]!=rec[0])
    out['calibration'] = dict(recordings=len(train),windows=len({k[:2] for k in keys}),variants=len(keys),
                              maximum=highest,maximum_at=rec,max_if_omit_that_recording=next_rec)
    origins = sorted({r['source'] for r in rows})
    out['per_recording'] = []
    for origin in origins:
        group = [r for r in rows if r['source']==origin]
        out['per_recording'].append(dict(source=origin,n=len(group),before=sum(r['before_hit'] for r in group),
            after=sum(r['after_hit'] for r in group),added=sum(len(r['additions']) for r in group),
            misses=dict(Counter(r['miss_group'].split('_')[0] for r in group if r['miss_group']))))
    rng = np.random.default_rng(20261210)
    ix = rng.integers(0,len(origins),size=(10000,len(origins)))
    rec = out['per_recording']
    delta = np.array([r['after']-r['before'] for r in rec]); n = np.array([r['n'] for r in rec])
    out['paired_recall_gain_pp_ci95'] = np.percentile(100*delta[ix].sum(1)/n[ix].sum(1),[2.5,97.5]).tolist()
    bounds = [-np.inf,-10.,-5.,0.,5.,10.,np.inf]
    out['local_snr_bins'] = []
    for lo,hi in zip(bounds,bounds[1:]):
        subset = [r for r in rows if lo<=r['local_snr_db']<hi]
        out['local_snr_bins'].append(dict(lo=lo if np.isfinite(lo) else None,hi=hi if np.isfinite(hi) else None,
           n=len(subset),sources=len({r['source'] for r in subset}),before=sum(r['before_hit'] for r in subset),
           after=sum(r['after_hit'] for r in subset)))
    out['shift_controls'] = {}
    for control in sorted({k for r in rows for k in r['shift_controls']}):
        pairs = [r['shift_controls'][control] for r in rows if control in r['shift_controls']]
        out['shift_controls'][control] = dict(n=len(pairs),before=sum(b for b,a in pairs),after=sum(a for b,a in pairs),
                                              gain=sum(a and not b for b,a in pairs))
    out['support_by_category'] = {}
    for k in categories:
        v = [a for a in alerts if a['category']==k]
        out['support_by_category'][k] = {name:quant([a[name] for a in v]) for name in
            ('peak_support_fraction','longest_unsupported_frames','mean_abs_peak_offset_hz','strongest5_positive_fraction')}
    out['background_sets'] = {}
    for ds in (*SETS,'all'):
        v = [r for r in backgrounds if r['dataset']==ds or ds=='all']
        hours = sum(r['seconds'] for r in v)/3600
        block = dict(recordings=len(v),hours=hours)
        for key in ['before',str(CUT_PATH)]:
            vals = [r['counts'][key] for r in v]
            rates = np.array([n*3600/r['seconds'] for n,r in zip(vals,v)])
            block[key] = dict(count=sum(vals),per_hour=sum(vals)/hours,recordings_with_alerts=sum(x>0 for x in vals),
                              recording_rates=quant(rates))
        out['background_sets'][ds] = block
    out['working_points'] = []
    for cut in ('before',*CUTS):
        b = [r['counts'][str(cut)] for r in backgrounds]
        n = sum(r['before_hit'] or (cut!='before' and any(x['strict'] for x in
            [x for x in r['top'] if x['score']>cut][:3-r['before_alerts']])) for r in rows)
        out['working_points'].append(dict(cut=cut,hits=n,cases=len(rows),background_alerts=sum(b),
                                         background_hours=out['background_sets']['all']['hours'],
                                         background_per_hour=sum(b)/out['background_sets']['all']['hours']))
    out['training_audio'] = 'ISD training, disjoint source dataset'
    save(OUT/'summary.json',out)
    print(json.dumps(out,ensure_ascii=True,indent=2),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['cases','backgrounds','summarize'])
    parser.add_argument('--workers',type=int,choices=[1,2,3,4],default=1)
    args = parser.parse_args()
    if args.mode=='cases':
        audit_cases(args.workers)
    else:
        {'backgrounds':scan_background,'summarize':summarize}[args.mode]()
