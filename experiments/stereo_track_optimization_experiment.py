"""Experimental-only score and gap-linking ablations for stereo spectral tracks."""
import numpy as np
HOP=256/22050

def rescored(track):
    # Shorter-duration penalty is sublinear; no labels used.
    d=len(track['times'])*HOP
    return float(np.sqrt(d)*track['mean_prominence_db']*(.5+.5*track['mean_channel_difference']))

def link_fragments(tracks, max_gap=.14, max_error=55., max_slope=1800., limit=120):
    """Greedy same-channel frequency extrapolation; keep original fragments too.
    Only observed peak points are kept. Gaps never become evidence points.
    """
    candidates=[dict(x) for x in tracks[:limit]];ordered=sorted(range(len(candidates)),key=lambda i:candidates[i]['start']);used=set();joined=[]
    for idx in ordered:
        if idx in used:continue
        cur=dict(candidates[idx]);used.add(idx);parts=1;weights=[cur['support_frames']];prom=[cur['mean_prominence_db']];side=[cur['mean_channel_difference']]
        while True:
            ts=np.asarray(cur['times'],dtype=float);fs=np.asarray(cur['frequencies'],dtype=float);n=min(4,len(ts));slope=float(np.polyfit(ts[-n:]-ts[-n],fs[-n:],1)[0]) if n>=2 else 0.;slope=float(np.clip(slope,-max_slope,max_slope));best=None
            for k in ordered:
                if k in used:continue
                c=candidates[k];gap=c['start']-cur['end']
                if gap<=HOP*.5 or gap>max_gap or c['channel']!=cur['channel']:continue
                prediction=fs[-1]+slope*gap;error=abs(c['frequencies'][0]-prediction)
                if error<=max_error and (best is None or (error,gap,k)<best):best=(error,gap,k)
            if best is None:break
            k=best[2];c=candidates[k];used.add(k);cur['times']=cur['times']+c['times'];cur['frequencies']=cur['frequencies']+c['frequencies'];cur['end']=c['end'];parts+=1;weights.append(c['support_frames']);prom.append(c['mean_prominence_db']);side.append(c['mean_channel_difference'])
        if parts>1:
            # Score only observed support, not gap duration.
            cur['support_frames']=int(sum(weights));cur['mean_prominence_db']=float(np.average(prom,weights=weights));cur['mean_channel_difference']=float(np.average(side,weights=weights));duration=cur['support_frames']*HOP;cur['score']=float(duration*cur['mean_prominence_db']*(.5+.5*cur['mean_channel_difference']));cur['parts']=parts;joined.append(cur)
    return candidates+joined

def actual_match(c,truth,shape):
    if c['channel']!=truth['channel']:return False
    t=np.asarray(c['times']);f=np.asarray(c['frequencies']);inside=(t>=truth['start'])&(t<=truth['end'])
    target=(truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(t-truth['start'])/(truth['end']-truth['start'])) if shape=='chirp' else np.full(t.shape,truth['frequency_hz'])
    return int(np.count_nonzero(inside&(np.abs(f-target)<=60)))>=3

def coverage(c,truth,shape):
    if c['channel']!=truth['channel']:return 0.
    t=np.asarray(c['times']);f=np.asarray(c['frequencies']);inside=(t>=truth['start'])&(t<=truth['end']);target=(truth['frequency_min_hz']+(truth['frequency_max_hz']-truth['frequency_min_hz'])*(t-truth['start'])/(truth['end']-truth['start'])) if shape=='chirp' else np.full(t.shape,truth['frequency_hz']);return min(1.,float(np.count_nonzero(inside&(np.abs(f-target)<=60))*HOP/(truth['end']-truth['start'])))
