"""Isolated local API/Worker end-to-end probe; no artificial compute."""
import os,sys,time,json,socket,subprocess,tempfile
from pathlib import Path
from datetime import datetime,timezone
import httpx
ROOT=Path(__file__).resolve().parents[1];BACKEND=ROOT/'backend'
def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def start(cmd,env):return subprocess.Popen(cmd,cwd=BACKEND,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
def stop(p,stop_file=None):
    if p and p.poll() is None:
        if stop_file:
            Path(stop_file).touch()
            try:p.wait(timeout=8)
            except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=8)
        else:
            p.terminate()
            try:p.wait(timeout=8)
            except subprocess.TimeoutExpired:p.kill();p.wait()
def wait(fn,limit=30):
    until=time.monotonic()+limit
    while time.monotonic()<until:
        try:
            v=fn()
            if v:return v
        except (httpx.HTTPError,ValueError):pass
        time.sleep(.1)
    raise TimeoutError('service or task timeout')
def sec(a,b):return (datetime.fromisoformat(a)-datetime.fromisoformat(b)).total_seconds()
with tempfile.TemporaryDirectory(dir=ROOT/'experiments',prefix='e2e-') as temp:
    env=os.environ.copy();env['DATABASE_URL']='sqlite:///'+(Path(temp)/'probe.sqlite3').as_posix();env['AUTO_CREATE_SCHEMA']='1';env['ENABLE_TEST_SHUTDOWN']='1';env['WORKER_STOP_FILE']=str(Path(temp)/'worker.stop');api=worker=None;p=port();base=f'http://127.0.0.1:{p}/api'
    try:
        api=start([sys.executable,'-m','uvicorn','main:app','--host','127.0.0.1','--port',str(p)],env)
        with httpx.Client(timeout=5,trust_env=False) as c:
            wait(lambda:c.get(base+'/health').status_code==200)
            room=c.post(base+'/rooms',json={'name':'benchmark'}).json();code=room['code'];h={'Authorization':'Bearer '+room['token']};root=base+f'/rooms/{code}'
            c.post(root+'/role',json={'role':'listener'},headers=h).raise_for_status()
            worker=start([sys.executable,'forensics.py'],env);runs=[]
            for method in ('right','left'):
                t=time.perf_counter();r=c.post(root+'/analysis',json={'start':4,'end':6,'method':method},headers=h);r.raise_for_status();create_seconds=time.perf_counter()-t;task=r.json()['id']
                result=wait(lambda:(x if (x:=c.get(root+f'/analysis/{task}',headers=h).json())['status']=='succeeded' else None));end_to_end=time.perf_counter()-t
                q=time.perf_counter();c.get(root+f'/analysis/{task}',headers=h).raise_for_status();read_seconds=time.perf_counter()-q
                runs.append({'task_id':task,'method':method,'create_http_seconds':create_seconds,'end_to_end_observed_seconds':end_to_end,'queue_wait_seconds':sec(result['started_at'],result['created_at']),'worker_duration_seconds':result['duration_seconds'],'status_read_http_seconds':read_seconds})
            q=time.perf_counter();reused=c.post(root+'/analysis',json={'start':4,'end':6,'method':'right'},headers=h).json();reuse_seconds=time.perf_counter()-q
            report={'recorded_at_utc':datetime.now(timezone.utc).isoformat(),'environment':'local Windows, temporary SQLite, one API process, one Worker process','poll_interval_seconds':0.1,'runs':runs,'reuse':{'same_task_id':reused['id']==runs[0]['task_id'],'request_seconds':reuse_seconds},'not_measured':['isolated database read/write times','resource utilization','throughput under concurrency'],'note':'One cold right-channel task and one warm left-channel task; status polling adds up to 0.1s observation delay.'}
            (ROOT/'experiments'/'local_e2e.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8');print(json.dumps(report,indent=2,ensure_ascii=False))
    finally:
        stop(worker,Path(env['WORKER_STOP_FILE']))
        if api and api.poll() is None:
            try:
                with httpx.Client(timeout=3,trust_env=False) as shutdown_client:
                    shutdown_client.post(base+'/_test/shutdown')
            except httpx.HTTPError:pass
            stop(api)
