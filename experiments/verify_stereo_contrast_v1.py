"""Verify frozen inputs, paired result counts, and the public detector entry point."""
import hashlib
import numpy as np
import evaluate_stereo_contrast_v1 as v
from evaluate_sweep_snr import generate
from stereo_background_contrast import detect

def main():
    a=v.a
    cfg=a.read(v.FROZEN);data=a.read(v.OUT/'paired_replay.json');result=a.read(v.OUT/'results.json')
    assert cfg['hashes']==v.fingerprint()
    assert result['freeze_hash']==data['freeze_hash']==a.sha(v.FROZEN)
    assert result['replay_hash']==a.sha(v.OUT/'paired_replay.json')
    assert set(tuple(x) for x in cfg['evaluation_files'])=={(x['source'],x['sha256']) for x in data['rows']}
    assert {r['site'] for r in cfg['calibration']}.isdisjoint(r['site'] for r in data['rows'])
    assert all(row['outputs'][m]['n']>=row['outputs']['base']['n'] for r in data['rows']
               for row in r['signals'] for m in v.M)
    summ=result['summary']; rows=data['rows']
    for m in v.M:
        assert summ[m]['bg']==sum(b['trace']['outputs'][m]['n'] for r in rows for b in r['bg'])
        weak=[s for r in rows for s in r['signals'] if s['shape']=='chirp' and s['snr']==-25]
        assert len(weak)==72 and summ[m]['chirp_-25']['hits']==sum(s['outputs'][m]['hit'] for s in weak)
    # Regenerate one input, then compare actual emitted trajectories, without passing labels into detect.
    r=rows[0];x=a.audio_from_file(v.p.TRAIN/r['source'])[:8*v.w.RATE]
    rng=np.random.default_rng(int.from_bytes(hashlib.sha256(f"isd-stage1-v1:{r['sha256']}:0".encode()).digest()[:8],'big'))
    raw,q=generate(x,'none',float(rng.uniform(450,3900)),float(rng.uniform(2,5.7)),int(rng.integers(0,2)),270.,1,-25.)
    alert=detect(raw,cfg['thresholds']['full']); ref=r['signals'][0]['outputs']['full']
    assert len(alert)==ref['n'] and a.hit(alert,q)==ref['hit']
    print('VERIFIED',len(rows),'files',len(weak),'weak cases, detector replay OK')
    print('exposure',result['seconds'],'s; CI gain pp',result['weak_delta_pp_ci'],'delta bg/h',result['bg_delta_rate_ci'])
    for m in v.M:
        print(m,*(summ[m][k]['hits'] for k in ['chirp_-25','chirp_-20','chirp_-15','chirp_bleed_-25','tone_-25','pulse_train_-25']),
              'bg',summ[m]['bg'],'weak alerts',summ[m]['chirp_-25']['alerts'])
    for site in sorted({r['site'] for r in result['recordings']}):
        rr=[r for r in result['recordings'] if r['site']==site]
        print(site,'gains',sum(r['delta_hits'] for r in rr),'extra bg',sum(r['delta_bg'] for r in rr))

if __name__=='__main__':main()
