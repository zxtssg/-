from __future__ import annotations
import io, wave, time, json, os, socket, secrets, hashlib, threading
from datetime import datetime, timedelta, timezone
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OMP_NUM_THREADS','1')
import numpy as np
from scipy import signal
from sqlalchemy import select, update, or_
from sqlalchemy.orm import Session

VERSION = 'fft-stereo-v1'
LEASE_SECONDS=max(2,min(3600,int(os.getenv('WORKER_LEASE_SECONDS','300'))))
_FIRST_TASK = True
def stamp(): return datetime.now(timezone.utc).isoformat()
def analyse(raw: bytes, start: float, end: float, method: str, n_fft: int | None = None, hop_length: int | None = None):
    with wave.open(io.BytesIO(raw), 'rb') as w:
        rate=w.getframerate(); channels=w.getnchannels()
        samples=np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').reshape(-1,channels).astype(np.float64)/32768
    segment=samples[int(start*rate):int(end*rate)]
    if len(segment)<rate//4: raise ValueError('分析区间过短')
    if method=='left': x=segment[:,0]
    elif method=='right': x=segment[:,-1]
    elif method=='difference': x=segment[:,0]-segment[:,-1]
    else: x=segment.mean(axis=1)
    n=min(int(n_fft) if n_fft else 2048,len(x)); n=max(32,n)
    hop=min(int(hop_length) if hop_length else max(1,n//2),n-1)
    freq, ts, z=signal.stft(x,rate,nperseg=n,noverlap=n-hop,boundary=None)
    power=np.abs(z); spectrum=power.mean(axis=1); indices=signal.find_peaks(spectrum)[0]
    peaks=sorted(indices,key=lambda i: spectrum[i],reverse=True)[:8]
    # Compact, genuine time-frequency bins: max pooling in time, frequencies to 5 kHz.
    keep=np.flatnonzero(freq<=5000); bins=np.array_split(np.arange(len(ts)),min(60,len(ts)))
    rows=np.array_split(keep,min(80,len(keep)))
    heat=[[round(float(power[np.ix_(row,col)].max()),6) for col in bins] for row in rows]
    wave_bins=np.array_split(x,min(500,len(x)))
    result={'sample_rate':rate,'channels':channels,'duration':len(samples)/rate,'start':start,'end':end,'method':method,
      'n_fft':n,'hop_length':hop,'source_samples':len(x),
      'waveform':[round(float(np.max(np.abs(b))),5) for b in wave_bins],
      'peaks':[{'hz':round(float(freq[i]),1),'magnitude':round(float(spectrum[i]),6)} for i in peaks],
      'heatmap':heat,'frequencies':[round(float(freq[row].mean()),1) for row in rows],
      'times':[round(float(start+ts[col].mean()),2) for col in bins]}
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes((np.clip(x,-1,1)*32767).astype('<i2').tobytes())
    return result,out.getvalue()

def run_once():
    global _FIRST_TASK
    # Import only inside worker entrypoint; the API never executes this calculation.
    from main import engine, AnalysisTask, sample_sound, stft_source_path
    now=stamp(); lease=(datetime.now(timezone.utc)+timedelta(seconds=LEASE_SECONDS)).isoformat()
    with Session(engine) as db:
        # Conditional update is the claim: competing workers cannot both win it.
        candidate=db.scalar(select(AnalysisTask.id).where(AnalysisTask.task_type=='stft',or_(AnalysisTask.status=='pending',
            (AnalysisTask.status=='running') & (AnalysisTask.lease_until<now))).order_by(AnalysisTask.id).limit(1))
        if candidate is None: return False
        owner=socket.gethostname()+'-'+secrets.token_hex(8)
        changed=db.execute(update(AnalysisTask).where(AnalysisTask.id==candidate,AnalysisTask.task_type=='stft',or_(AnalysisTask.status=='pending',
            (AnalysisTask.status=='running') & (AnalysisTask.lease_until<now))).values(status='running',worker=owner,started_at=now,lease_until=lease,attempts=AnalysisTask.attempts+1))
        db.commit()
        if changed.rowcount!=1: return True
        task=db.get(AnalysisTask,candidate)
        if task.attempts>3:
            task.status='failed'; task.error='任务租约多次过期';task.finished_at=stamp();db.commit();return True
        params=json.loads(task.params)
    from phase2a_telemetry import task_clock, task_cost, worker_config
    started=task_clock()
    cold_start=_FIRST_TASK
    _FIRST_TASK=False
    # Phase 2B: one serial STFT task per Pod, so the sampled container peak is the
    # observed memory of that task including interpreter/Pod residency.
    memory_stop=threading.Event()
    memory_observed={'peak':None}
    memory_thread=None
    if os.getenv('PHASE2B_TASK_MEMORY_SAMPLING')=='1':
        from pathlib import Path as _Path
        def sample_memory():
            for path in (_Path('/sys/fs/cgroup/memory.current'),_Path('/sys/fs/cgroup/memory/memory.usage_in_bytes')):
                if path.is_file(): break
            else: return
            while not memory_stop.is_set():
                try: memory_observed['peak']=max(memory_observed['peak'] or 0,int(path.read_text()))
                except (OSError,ValueError): pass
                memory_stop.wait(.02)
        memory_thread=threading.Thread(target=sample_memory,name='stft-task-memory',daemon=True)
        memory_thread.start()
    try:
        if params.get('version') != VERSION: raise ValueError('分析算法版本不匹配，请重新提交任务')
        sample=params.get('sample','case')
        raw=stft_source_path(params['audio_id']).read_bytes() if params.get('audio_id') else sample_sound(sample)
        if params.get('content_sha256') and hashlib.sha256(raw).hexdigest()!=params['content_sha256']:
            raise ValueError('录音内容版本不匹配，请重新提交任务')
        result,audio=analyse(raw,params['start'],params['end'],params['method'],params.get('n_fft'),params.get('hop_length'))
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
        result['telemetry']={**task_cost(started),**worker_config(),
            'input_bytes':len(raw),'n_fft':result['n_fft'],'hop_length':result['hop_length'],
            'audio_id':params.get('audio_id') or 'builtin-story',
            'cold_start':cold_start,'cpu_attribution':'serial_worker_process_time_delta'}
        error=None
    except Exception as exc:
        result=audio=None;error=str(exc)[:500]
    finally:
        memory_stop.set()
        if memory_thread is not None:
            memory_thread.join(timeout=1)
        if result is not None and 'telemetry' in result:
            result['telemetry']['task_container_memory_peak_bytes']=memory_observed['peak']
            result['telemetry']['memory_attribution']='serial_pod_container_current_sampled_20ms'
    # Commit only if the claim is still ours, atomically with the result write.
    values={'duration_seconds':time.perf_counter()-started[0],'finished_at':stamp(),
            'lease_until':None,'status':'failed' if error else 'succeeded','error':error}
    if result is not None:
        values['result']=json.dumps(result)
        # Regenerated segment audio is only meaningful for the built-in clue clip;
        # independent TARA sources would otherwise bloat the task table.
        if not params.get('audio_id'): values['audio']=audio
    finish_task(engine, AnalysisTask, candidate, owner, values)
    return True

def finish_task(engine, task_model, task_id, owner, values):
    with Session(engine) as db:
        changed=db.execute(update(task_model).where(task_model.id==task_id,
            task_model.status=='running',task_model.worker==owner).values(**values)).rowcount
        db.commit()
        return changed==1

def poll_once():
    from sqlalchemy.exc import OperationalError
    try:
        return run_once()
    except OperationalError:
        import logging
        logging.getLogger(__name__).warning('Database unavailable; worker will retry')
        return False

if __name__=='__main__':
    from phase2a_telemetry import serve_metrics
    serve_metrics()
    import signal as signals
    stopping=False
    def stop(*_):
        global stopping
        stopping=True
    signals.signal(signals.SIGTERM,stop);signals.signal(signals.SIGINT,stop)
    heartbeat=os.getenv('WORKER_HEARTBEAT_FILE', '/tmp/other-clue-worker.heartbeat' if os.name!='nt' else '')
    stop_file=os.getenv('WORKER_STOP_FILE')
    while not stopping and not (stop_file and os.path.exists(stop_file)):
        if heartbeat:
            from pathlib import Path
            Path(heartbeat).write_text(stamp(),encoding='utf-8')
        if not poll_once(): time.sleep(1)
    from main import engine
    engine.dispose()
