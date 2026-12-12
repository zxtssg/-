"""Conservative duplicate suppression against a preserved flat Guard event."""
import numpy as np

def _flat(track):
    t=np.asarray(track.get('times',[]),float)
    f=np.asarray(track.get('frequencies',[]),float)
    if len(t)<5 or len(t)!=len(f) or t[-1]-t[0]<.5:return False
    return abs(float(np.polyfit(t-t[0],f,1)[0]))<25.

def _matches_flat(candidate,guard):
    if candidate.get('channel')!=guard.get('channel'):return False
    evidence=candidate.get('evidence',{})
    if float(evidence.get('flat_margin',0.))>-2.:return False
    tc=np.asarray(candidate.get('times',[]),float);fc=np.asarray(candidate.get('frequencies',[]),float)
    tg=np.asarray(guard.get('times',[]),float);fg=np.asarray(guard.get('frequencies',[]),float)
    if len(tc)<5 or len(tg)<5:return False
    lo=max(float(tc[0]),float(tg[0]));hi=min(float(tc[-1]),float(tg[-1]))
    if hi<=lo or (hi-lo)/(tc[-1]-tc[0])<.8:return False
    ts=tc[(tc>=lo)&(tc<=hi)]
    if len(ts)<5:return False
    return float(np.mean(np.abs(np.interp(ts,tc,fc)-np.interp(ts,tg,fg))))<=35.

def suppress(events):
    """Protect all guard events. Remove only candidates resembling a flat guard."""
    guards=[e['representative'] for e in events if e['guard_kind'] is not None and _flat(e['representative'])]
    if not guards:return events
    result=[]
    for e in events:
        if e['guard_kind'] is not None or not any(_matches_flat(e['representative'],g) for g in guards):
            result.append(e)
    return result
