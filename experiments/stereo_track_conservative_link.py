"""Exploratory conservative track linking; originals retained; no interpolated evidence."""
import numpy as np
import stereo_track_optimization_experiment as old

def link_fragments(tracks, max_gap=.14, max_error=55., max_slope=1800., limit=120):
    candidates=[dict(x) for x in tracks[:limit]]
    order=sorted(range(len(candidates)), key=lambda i:candidates[i]['start'])
    used=set(); joined=[]
    def slope(x, end):
        t=np.asarray(x['times'],dtype=float); f=np.asarray(x['frequencies'],dtype=float)
        if len(t)<4:return None
        t=t[-4:] if end else t[:4]; f=f[-4:] if end else f[:4]
        return float(np.polyfit(t-t[0],f,1)[0])
    for i in order:
        if i in used: continue
        cur=dict(candidates[i]); last=candidates[i]; used.add(i); parts=[last]
        while True:
            a=slope(last,True)
            if a is None or abs(a)>max_slope: break
            choices=[]
            for k in order:
                if k in used:continue
                c=candidates[k]; gap=c['start']-last['end']
                if gap<=old.HOP*.5 or gap>max_gap or c['channel']!=last['channel']:continue
                b=slope(c,False)
                if b is None or abs(b)>max_slope or abs(a-b)>450:continue
                if a*b<0 and min(abs(a),abs(b))>150:continue
                if min(last['mean_prominence_db'],c['mean_prominence_db'])<3:continue
                forward=abs(c['frequencies'][0]-(last['frequencies'][-1]+a*gap))
                backward=abs(last['frequencies'][-1]-(c['frequencies'][0]-b*gap))
                if max(forward,backward)<=max_error:choices.append((max(forward,backward),gap,k))
            if not choices:break
            k=min(choices)[2]; c=candidates[k]; used.add(k); parts.append(c); last=c
            cur['times']=cur['times']+c['times'];cur['frequencies']=cur['frequencies']+c['frequencies'];cur['end']=c['end']
        if len(parts)>1:
            w=[x['support_frames'] for x in parts];cur['support_frames']=sum(w)
            for field in ('mean_prominence_db','mean_channel_difference'):cur[field]=float(np.average([x[field] for x in parts],weights=w))
            cur['score']=float(cur['support_frames']*old.HOP*cur['mean_prominence_db']*(.5+.5*cur['mean_channel_difference']));cur['parts']=len(parts);joined.append(cur)
    return candidates+joined
