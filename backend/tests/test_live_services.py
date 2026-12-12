"""A live two-API/one-worker SQLite integration, using an isolated temporary database."""
import os, socket, subprocess, sys, tempfile, time
from pathlib import Path
import httpx

BACKEND=Path(__file__).resolve().parents[1]
def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
def start(command, env):
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    return subprocess.Popen(command,cwd=BACKEND,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
def stop(p, stop_file=None):
    if p and p.poll() is None:
        if stop_file:
            Path(stop_file).touch()
            try:p.wait(timeout=8)
            except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=8)
        else:
            p.terminate()
            try:p.wait(timeout=8)
            except subprocess.TimeoutExpired:p.kill();p.wait()
def until(predicate,seconds=25):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            value=predicate()
            if value:return value
        except (httpx.HTTPError,ValueError): pass
        time.sleep(.15)
    raise AssertionError('service did not become ready')

def test_live_two_api_one_worker_and_restart():
    with tempfile.TemporaryDirectory(prefix='other-clue-live-') as temp:
        env=os.environ.copy();env['DATABASE_URL']='sqlite:///'+(Path(temp)/'live.sqlite3').as_posix();env['AUTO_CREATE_SCHEMA']='1';env['ENABLE_TEST_SHUTDOWN']='1';env['WORKER_STOP_FILE']=str(Path(temp)/'worker.stop')
        stop_file=Path(env['WORKER_STOP_FILE'])
        a,b=port(),port(); api1=api2=worker=None
        def launch(p):return start([sys.executable,'-m','uvicorn','main:app','--host','127.0.0.1','--port',str(p)],env)
        def url(p,path):return f'http://127.0.0.1:{p}/api'+path
        def headers(t):return {'Authorization':'Bearer '+t}
        with httpx.Client(timeout=10,trust_env=False) as c:
          try:
            api1=launch(a);until(lambda:c.get(url(a,'/health')).status_code==200)
            api2=launch(b);until(lambda:c.get(url(b,'/health')).status_code==200)
            created=c.post(url(a,'/rooms'),json={'name':'听众'}).json();code=created['code']; listener=created['token'];root=f'/rooms/{code}'
            staff=c.post(url(b,'/rooms/join'),json={'code':code,'name':'员工'}).json()['token']
            reporter=c.post(url(a,'/rooms/join'),json={'code':code,'name':'记者'}).json()['token']
            for token,role in [(listener,'listener'),(staff,'staff'),(reporter,'reporter')]:
                assert c.post(url(b,root+'/role'),headers=headers(token),json={'role':role}).status_code==200
            for token,clue in [(listener,'L1'),(staff,'E1'),(staff,'E2'),(reporter,'R1'),(reporter,'R3')]:
                assert c.post(url(a,root+'/share'),headers=headers(token),json={'clue_id':clue}).status_code==200
            path=root+'/analysis';created=c.post(url(a,path),headers=headers(listener),json={'start':4,'end':6,'method':'right'}).json();task=created['id']
            assert created['status']=='pending'
            assert c.get(url(b,path+f'/{task}'),headers=headers(staff)).status_code==404
            worker=start([sys.executable,'forensics.py'],env)
            result=until(lambda:(r if (r:=c.get(url(b,path+f'/{task}'),headers=headers(listener)).json())['status']=='succeeded' else None))
            assert any(abs(peak['hz']-2400)<20 for peak in result['result']['peaks'])
            assert c.post(url(b,path+f'/{task}/publish'),headers=headers(listener)).status_code==200
            assert any(x['id']=='F'+str(task) for x in c.get(url(a,root+'/board'),headers=headers(staff)).json()['cards'])
            answers=[{'question_id':'source','option_id':'digital','clue_id':'F'+str(task)}, {'question_id':'cause','option_id':'scheduled','clue_id':'E2'}, {'question_id':'departure','option_id':'protect','clue_id':'R3'}]
            submission=c.post(url(b,root+'/submissions'),headers=headers(reporter),json={'answers':answers}).json()
            assert submission['can_reveal'] and submission['score']==3
            assert c.post(url(a,root+'/reveal/'+str(submission['id'])),headers=headers(staff)).status_code==200
            assert c.get(url(b,root+'/result'),headers=headers(reporter)).status_code==200
            stop(worker,stop_file);worker=None;stop_file.unlink(missing_ok=True)
            c.post(url(a,'/_test/shutdown'));stop(api1);api1=None
            api1=launch(a);until(lambda:c.get(url(a,'/health')).status_code==200)
            assert c.get(url(a,path+f'/{task}'),headers=headers(listener)).json()['status']=='succeeded'
            assert c.get(url(a,path+f'/{task}/audio'),headers=headers(staff)).content.startswith(b'RIFF')
          finally:
            stop(worker,stop_file)
            for process,port_no in ((api1,a),(api2,b)):
                if process and process.poll() is None:
                    try:c.post(url(port_no,'/_test/shutdown'),timeout=3)
                    except httpx.HTTPError:pass
                    stop(process)


def test_worker_killed_during_claim_recovers_after_natural_short_lease():
    import sqlite3
    from contextlib import closing
    with tempfile.TemporaryDirectory(prefix='other-clue-crash-') as temp:
        dbfile=Path(temp)/'crash.sqlite3'
        env=os.environ.copy();env['DATABASE_URL']='sqlite:///'+dbfile.as_posix();env['AUTO_CREATE_SCHEMA']='1';env['WORKER_LEASE_SECONDS']='2';env['ENABLE_TEST_SHUTDOWN']='1';env['WORKER_STOP_FILE']=str(Path(temp)/'worker.stop')
        stop_file=Path(env['WORKER_STOP_FILE'])
        p=port();api=worker=None
        def url(path):return f'http://127.0.0.1:{p}/api'+path
        with httpx.Client(timeout=10,trust_env=False) as c:
          try:
            api=start([sys.executable,'-m','uvicorn','main:app','--host','127.0.0.1','--port',str(p)],env)
            until(lambda:c.get(url('/health')).status_code==200)
            info=c.post(url('/rooms'),json={'name':'崩溃恢复测试'}).json();code=info['code'];auth={'Authorization':'Bearer '+info['token']};root=f'/rooms/{code}'
            assert c.post(url(root+'/role'),headers=auth,json={'role':'listener'}).status_code==200
            task=c.post(url(root+'/analysis'),headers=auth,json={'start':0,'end':8,'method':'right'}).json()['id']
            worker=start([sys.executable,'forensics.py'],env)
            deadline=time.monotonic()+20;running=False
            while time.monotonic()<deadline:
                with closing(sqlite3.connect(dbfile,timeout=3)) as db:
                    row=db.execute('SELECT status FROM analysis_tasks WHERE id=?',(task,)).fetchone()
                if row and row[0]=='running':
                    worker.kill();worker.wait(timeout=8);worker=None;running=True;break
                if row and row[0]=='succeeded': break
                time.sleep(.002)
            assert running,'Worker completed before crash could be injected'
            with closing(sqlite3.connect(dbfile,timeout=3)) as db:
                row=db.execute('SELECT status,attempts FROM analysis_tasks WHERE id=?',(task,)).fetchone()
                assert row==('running',1),row
            recovery_started=time.monotonic()
            worker=start([sys.executable,'forensics.py'],env)
            result=until(lambda:(r if (r:=c.get(url(root+f'/analysis/{task}'),headers=auth).json())['status']=='succeeded' else None))
            assert result['duration_seconds']>=0
            print(f'natural_short_lease_recovery_seconds={time.monotonic()-recovery_started:.3f}')
            with closing(sqlite3.connect(dbfile,timeout=3)) as db: assert db.execute('SELECT attempts FROM analysis_tasks WHERE id=?',(task,)).fetchone()[0]==2
          finally:
            stop(worker,stop_file)
            if api and api.poll() is None:
                try:c.post(url('/_test/shutdown'),timeout=3)
                except httpx.HTTPError:pass
                stop(api)
