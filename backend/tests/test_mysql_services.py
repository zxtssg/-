"""Opt-in real MySQL test; INTEGRATION_DATABASE_URL must point at a disposable schema."""
import os, sys, time, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
import httpx, pytest
from pathlib import Path
from sqlalchemy import create_engine, text
from test_live_services import port, start, stop, until

URL=os.getenv('INTEGRATION_DATABASE_URL')
@pytest.mark.skipif(not URL,reason='set INTEGRATION_DATABASE_URL to a disposable MySQL schema')
def test_mysql_two_apis_two_workers():
    env=os.environ.copy();env['DATABASE_URL']=URL;env['AUTO_CREATE_SCHEMA']='0'
    a,b=port(),port();p1=p2=w1=w2=None
    def launch(p):return start([sys.executable,'-m','uvicorn','main:app','--host','127.0.0.1','--port',str(p)],env)
    def url(p,path):return f'http://127.0.0.1:{p}/api'+path
    def h(t):return {'Authorization':'Bearer '+t}
    log=tempfile.TemporaryFile(mode='w+t',encoding='utf8')
    def launch_worker():
        return subprocess.Popen([sys.executable,'forensics.py'],cwd=Path(__file__).resolve().parents[1],env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    try:
      p1=launch(a);p2=launch(b)
      with httpx.Client(timeout=8) as c:
        until(lambda:c.get(url(a,'/health')).status_code==200);until(lambda:c.get(url(b,'/health')).status_code==200)
        r=c.post(url(a,'/rooms'),json={'name':'甲'}).json();code=r['code'];t1=r['token'];room=f'/rooms/{code}'
        t2=c.post(url(b,'/rooms/join'),json={'name':'乙','code':code}).json()['token']
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(lambda pair:httpx.post(url(pair[0],room+'/role'),headers=h(pair[1]),json={'role':'listener'},timeout=8).status_code,[(a,t1),(b,t2)]))
        assert sorted(statuses)==[200,409],statuses
        listener=t1 if statuses[0]==200 else t2;staff=t2 if statuses[0]==200 else t1
        assert c.post(url(b,room+'/role'),headers=h(staff),json={'role':'staff'}).status_code==200
        with ThreadPoolExecutor(max_workers=2) as pool:
            joins=list(pool.map(lambda p:httpx.post(url(p,'/rooms/join'),json={'name':'第三人','code':code},timeout=8),[a,b]))
        assert sorted(r.status_code for r in joins)==[200,409]
        reporter=next(r.json()['token'] for r in joins if r.status_code==200)
        assert c.post(url(a,room+'/role'),headers=h(reporter),json={'role':'reporter'}).status_code==200
        with ThreadPoolExecutor(max_workers=2) as pool:
            shares=list(pool.map(lambda p:httpx.post(url(p,room+'/share'),headers=h(listener),json={'clue_id':'L1'},timeout=8).status_code,[a,b]))
        assert shares==[200,200],shares
        assert len(c.get(url(a,room+'/board'),headers=h(staff)).json()['cards'])==1
        with ThreadPoolExecutor(max_workers=2) as pool:
            submitted=list(pool.map(lambda p:httpx.post(url(p,room+'/analysis'),headers=h(listener),json={'start':4,'end':6,'method':'right'},timeout=8),[a,b]))
        assert all(r.status_code==200 for r in submitted)
        assert submitted[0].json()['id']==submitted[1].json()['id']
        task=submitted[0].json()['id']
        assert c.get(url(b,room+f'/analysis/{task}'),headers=h(staff)).status_code==404
        w1=launch_worker();w2=launch_worker()
        try:
            result=until(lambda:(r if (r:=c.get(url(b,room+f'/analysis/{task}'),headers=h(listener)).json())['status']=='succeeded' else None),seconds=20)
        except AssertionError:
            log.flush();log.seek(0);pytest.fail(f'Worker exits: {w1.poll()}, {w2.poll()}; log: {log.read()}')
        assert any(abs(x['hz']-2400)<20 for x in result['result']['peaks'])
        engine=create_engine(URL)
        with engine.connect() as db: assert db.execute(text('SELECT attempts FROM analysis_tasks WHERE id=:id'),{'id':task}).scalar_one()==1
        engine.dispose()
        with ThreadPoolExecutor(max_workers=2) as pool:
            pubs=list(pool.map(lambda p:httpx.post(url(p,room+f'/analysis/{task}/publish'),headers=h(listener),json={},timeout=8).status_code,[a,b]))
        assert pubs==[200,200],pubs
        assert sum(card['id']=='F'+str(task) for card in c.get(url(a,room+'/board'),headers=h(staff)).json()['cards'])==1
        assert c.get(url(b,room+f'/analysis/{task}/audio'),headers=h(staff)).content.startswith(b'RIFF')
        for who,clue in [(staff,'E1'),(staff,'E2'),(reporter,'R1'),(reporter,'R3')]:
            assert c.post(url(a,room+'/share'),headers=h(who),json={'clue_id':clue}).status_code==200
        answers=[{'question_id':'source','option_id':'digital','clue_id':'F'+str(task)},{'question_id':'cause','option_id':'scheduled','clue_id':'E2'},{'question_id':'departure','option_id':'protect','clue_id':'R3'}]
        sub=c.post(url(b,room+'/submissions'),headers=h(reporter),json={'answers':answers}).json()
        assert sub['score']==3 and sub['can_reveal']
        assert c.post(url(a,room+'/reveal/'+str(sub['id'])),headers=h(staff)).status_code==200
        assert c.get(url(b,room+'/result'),headers=h(listener)).status_code==200
        other=c.post(url(a,'/rooms'),json={'name':'其他房间'}).json()
        assert c.get(url(b,f"/rooms/{other['code']}/analysis/{task}"),headers=h(other['token'])).status_code==404
        stop(p1);p1=launch(a);until(lambda:c.get(url(a,'/health')).status_code==200)
        assert c.get(url(a,room+f'/analysis/{task}'),headers=h(listener)).json()['status']=='succeeded'
    finally:
        for p in (w1,w2,p1,p2):stop(p)
        log.close()
