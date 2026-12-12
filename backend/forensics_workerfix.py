from __future__ import annotations
import io, wave, time, json, os, socket, secrets, hashlib
from datetime import datetime, timedelta, timezone
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OMP_NUM_THREADS','1')
import numpy as np
from scipy import signal
from sqlalchemy import select, update, or_
from sqlalchemy.orm import Session

VERSION = 'fft-stereo-v1'
LEASE_SECONDS=max(2,min(3600,int(os.getenv('WORKER_LEASE_SECONDS','300'))))
def stamp(): return datetime.now(timezone.utc).isoformat()
def analyse(raw: bytes, start: float, end: float, method: str):
    with wave.open(io.BytesIO(raw), 'rb') as w:
        rate=w.getframerate(); channels=w.getnchannels()
        samples=np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').reshape(-1,channels).astype(np.float64)/32768
    segment=samples[int(start*rate):int(end*rate)]
    if len(segment)<rate//4: raise ValueError('分析区间过短')
    if method=='left': x=segment[:,0]
    elif method=='right': x=segment[:,-1]
    elif method=='difference': x=segment[:,0]-segment[:,-1]
    else: x=segment.mean(axis=1)
    n=min(2048,len(x)); freq, ts, z=signal.stft(x,rate,nperseg=n,noverlap=n//2,boundary=None)
    power=np.abs(z); spectrum=power.mean(axis=1); indices=signal.find_peaks(spectrum)[0]
    peaks=sorted(indices,key=lambda i: spectrum[i],reverse=True)[:8]
    # Compact, genuine time-frequency bins: max pooling in time, frequencies to 5 kHz.
    keep=np.flatnonzero(freq<=5000); bins=np.array_split(np.arange(len(ts)),min(60,len(ts)))
    rows=np.array_split(keep,min(80,len(keep)))
    heat=[[round(float(power[np.ix_(row,col)].max()),6) for col in bins] for row in rows]
    wave_bins=np.array_split(x,min(500,len(x)))
    result={'sample_rate':rate,'channels':channels,'duration':len(samples)/rate,'start':start,'end':end,'method':method,
      'waveform':[round(float(np.max(np.abs(b))),5) for b in wave_bins],
      'peaks':[{'hz':round(float(freq[i]),1),'magnitude':round(float(spectrum[i]),6)} for i in peaks],
      'heatmap':heat,'frequencies':[round(float(freq[row].mean()),1) for row in rows],
      'times':[round(float(start+ts[col].mean()),2) for col in bins]}
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes((np.clip(x,-1,1)*32767).astype('<i2').tobytes())
    return result,out.getvalue()

def run_once():
    # Import only inside worker entrypoint; the API never executes this calculation.
    from main import engine, AnalysisTask, sample_sound
    now=stamp(); lease=(datetime.now(timezone.utc)+timedelta(seconds=LEASE_SECONDS)).isoformat()
    with Session(engine) as db:
        # Conditional update is the claim: competing workers cannot both win it.
        candidate=db.scalar(select(AnalysisTask.id).where(or_(AnalysisTask.status=='pending',
            (AnalysisTask.status=='running') & (AnalysisTask.lease_until<now))).order_by(AnalysisTask.id).limit(1))
        if candidate is None: return False
        owner=socket.gethostname()+'-'+secrets.token_hex(8)
        changed=db.execute(update(AnalysisTask).where(AnalysisTask.id==candidate,or_(AnalysisTask.status=='pending',
            (AnalysisTask.status=='running') & (AnalysisTask.lease_until<now))).values(status='running',worker=owner,started_at=now,lease_until=lease,attempts=AnalysisTask.attempts+1))
        db.commit()
        if changed.rowcount!=1: return True
        task=db.get(AnalysisTask,candidate)
        if task.attempts>3:
            task.status='failed'; task.error='任务租约多次过期';task.finished_at=stamp();db.commit();return True
        params=json.loads(task.params)
    started=time.perf_counter()
    try:
        if params.get('version') != VERSION: raise ValueError('分析算法版本不匹配，请重新提交任务')
        sample=params.get('sample','case')
        raw=sample_sound(sample)
        if params.get('content_sha256') and hashlib.sha256(raw).hexdigest()!=params['content_sha256']:
            raise ValueError('录音内容版本不匹配，请重新提交任务')
        result,audio=analyse(raw,params['start'],params['end'],params['method'])
        if params['method']=='auto':
            from stereo_locator import VERSION as LOCATOR_VERSION, locate
            if params.get('locator_version')!=LOCATOR_VERSION: raise ValueError('定位算法版本不匹配，请重新提交任务')
            result['locator']=locate(raw)
        elif params['method']=='auto_fusion':
            from stereo_locator_v2_fusion import VERSION as LOCATOR_VERSION, locate
            if params.get('locator_version')!=LOCATOR_VERSION: raise ValueError('定位算法版本不匹配，请重新提交任务')
            result['locator']=locate(raw)
        elif params['method']=='auto_snr_model':
            from stereo_locator_snr_model import VERSION as LOCATOR_VERSION, locate
            if params.get('locator_version')!=LOCATOR_VERSION: raise ValueError('定位算法版本不匹配，请重新提交任务')
            result['locator']=locate(raw)
        elif params['method']=='auto_weak90':
            from weak90_runtime.entry import VERSION as LOCATOR_VERSION, locate
            if params.get('locator_version')!=LOCATOR_VERSION: raise ValueError('定位算法版本不匹配，请重新提交任务')
            result['locator']=locate(raw)
        elif params['method'] in ('auto_track_group','auto_track_35','auto_track_pair'):
            from stereo_track_runtime import VERSION as TRACK_VERSION, PAIR_VERSION, locate
            expected=PAIR_VERSION if params['method']=='auto_track_pair' else TRACK_VERSION+('-35' if params['method']=='auto_track_35' else '-150')
            if params.get('locator_version')!=expected: raise ValueError('定位算法版本不匹配，请重新提交任务')
            result['locator']=locate(raw,params['method'])
        if sample!='case' and params['method'].startswith('auto'):
            # These maps are display-only; candidate inference above receives only raw audio.
            result['channel_heatmaps']={ch:analyse(raw,params['start'],params['end'],ch)[0]['heatmap'] for ch in ('left','right')}
        if sample=='demo_signal' and result.get('locator'):
            # Compare with known injected truth only after inference has completed.
            from demo_case import assess
            result['demo_assessment']=assess(result['locator'])
        error=None
    except Exception as exc:
        result=audio=None;error=str(exc)[:500]
    # Commit only if the claim is still ours, atomically with the result write.
    values={'duration_seconds':time.perf_counter()-started,'finished_at':stamp(),
            'lease_until':None,'status':'failed' if error else 'succeeded','error':error}
    if result is not None:
        values.update(result=json.dumps(result),audio=audio)
    finish_task(engine, AnalysisTask, candidate, owner, values)
    return True

def finish_task(engine, task_model, task_id, owner, values):
    with Session(engine) as db:
        changed=db.execute(update(task_model).where(task_model.id==task_id,
            task_model.status=='running',task_model.worker==owner).values(**values)).rowcount
        db.commit()
        return changed==1

def poll_once():
    """Survive transient database connectivity errors without logging credentials."""
    from sqlalchemy.exc import OperationalError
    try:
        return run_once()
    except OperationalError:
        import logging
        logging.getLogger(__name__).warning('Database unavailable; worker will retry')
        return False

if __name__=='__main__':
    import signal as signals
    stopping=False
    def stop(*_):
        global stopping
        stopping=True
    signals.signal(signals.SIGTERM,stop);signals.signal(signals.SIGINT,stop)
    heartbeat=os.getenv('WORKER_HEARTBEAT_FILE', '/tmp/other-clue-worker.heartbeat' if os.name!='nt' else '')
    while not stopping:
        if heartbeat:
            from pathlib import Path
            Path(heartbeat).write_text(stamp(),encoding='utf-8')
        if not poll_once(): time.sleep(1)
