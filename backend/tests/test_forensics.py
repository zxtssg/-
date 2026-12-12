import io, wave
import numpy as np
from sqlalchemy.orm import Session
from sqlalchemy import select
from test_game import client, create, join, role, post, get, share, close_database, remove_database_files
import main
import forensics

def test_analysis_signal_permissions_and_board():
    code,a=create();b=join(code,'同伴');role(code,a,'listener');role(code,b,'staff')
    params={'start':4,'end':6,'method':'right'}
    assert post(f'/rooms/{code}/analysis',params,b).status_code==403
    created=post(f'/rooms/{code}/analysis',params,a);assert created.status_code==200
    task=created.json();assert task['status']=='pending'
    assert post(f'/rooms/{code}/analysis',params,a).json()['id']==task['id']
    assert get(f'/rooms/{code}/analysis/{task["id"]}',b).status_code==404
    assert forensics.run_once()
    done=get(f'/rooms/{code}/analysis/{task["id"]}',a).json();assert done['status']=='succeeded'
    assert any(abs(p['hz']-2400)<15 for p in done['result']['peaks'])
    other,_=forensics.analyse(main.sound(),0,2,'right')
    assert not any(abs(p['hz']-2400)<15 for p in other['peaks'])
    left,_=forensics.analyse(main.sound(),4,6,'left')
    assert not any(abs(p['hz']-2400)<15 for p in left['peaks'])
    assert client.put(f'/api/rooms/{code}/analysis/{task["id"]}/note',json={'body':'观察到窄带信号'},headers={'Authorization':'Bearer '+a}).status_code==200
    assert post(f'/rooms/{code}/analysis/{task["id"]}/publish',{},a).status_code==200
    assert post(f'/rooms/{code}/analysis/{task["id"]}/publish',{},a).status_code==200
    assert get(f'/rooms/{code}/analysis/{task["id"]}',b).status_code==200
    card=next(c for c in get(f'/rooms/{code}/board',b).json()['cards'] if c['id']=='F'+str(task['id']))
    assert '2401' in card['summary'] or '2390' in card['summary']
    assert card['spectrum'] and max(card['spectrum'])==1
    assert post(f'/rooms/{code}/links',{'a':card['id'],'b':card['id'],'relation':'support'},a).status_code==422
    code2,c=create();role(code2,c,'listener')
    assert get(f'/rooms/{code2}/analysis/{task["id"]}',c).status_code==404
    main.engine.dispose()
    assert get(f'/rooms/{code}/analysis/{task["id"]}',a).json()['status']=='succeeded'
    print('audio_duration_seconds=',done['duration_seconds'])

def test_expired_lease_recovery():
    code,a=create();role(code,a,'listener')
    task=post(f'/rooms/{code}/analysis',{'start':3,'end':5,'method':'difference'},a).json()
    with Session(main.engine) as db:
        t=db.get(main.AnalysisTask,task['id']);t.status='running';t.worker='dead';t.attempts=1;t.lease_until='2000-01-01T00:00:00+00:00';db.commit()
    assert forensics.run_once()
    with Session(main.engine) as db:
        t=db.get(main.AnalysisTask,task['id']);assert t.status=='succeeded' and t.attempts==2 and t.worker!='dead'
def test_stale_worker_cannot_overwrite_new_claim():
    code,a=create();role(code,a,'listener')
    t=post(f'/rooms/{code}/analysis',{'start':0,'end':1,'method':'left'},a).json()
    with Session(main.engine) as db:
        row=db.get(main.AnalysisTask,t['id']);row.status='running';row.worker='new-owner';db.commit()
    assert not forensics.finish_task(main.engine,main.AnalysisTask,t['id'],'old-owner',{'status':'succeeded','result':'{}'})
    with Session(main.engine) as db:
        row=db.get(main.AnalysisTask,t['id']);assert row.status=='running' and row.worker=='new-owner' and row.result is None
    assert get(f'/rooms/{code}/analysis-updates',a).json()[0]['id']==t['id']
    assert get(f'/rooms/{code}/analysis-updates').status_code==401
    assert b'analysis_running_tasks' in client.get('/api/metrics').content
def test_http_metrics_are_real_process_counters():
    before=client.get('/api/metrics').text
    assert client.get('/api/health').status_code==200
    assert client.get('/api/health').status_code==200
    after=client.get('/api/metrics').text
    def count(body):
        return int(next(line.rsplit(' ',1)[1] for line in body.splitlines() if line.startswith('http_requests_total{method="GET",status_class="2xx"}')))
    assert count(after)>=count(before)+2
    assert 'http_request_duration_seconds_sum ' in after


def test_worker_rejects_changed_evidence_content():
    import json
    code,a=create();role(code,a,'listener')
    task=post(f'/rooms/{code}/analysis',{'start':2,'end':4,'method':'left'},a).json()
    assert len(task['params']['content_sha256'])==64
    with Session(main.engine) as db:
        row=db.get(main.AnalysisTask,task['id']);params=json.loads(row.params);params['content_sha256']='0'*64;row.params=json.dumps(params);db.commit()
    assert forensics.run_once()
    result=get(f'/rooms/{code}/analysis/{task["id"]}',a).json()
    assert result['status']=='failed' and '内容版本不匹配' in result['error']
def test_business_metrics_exclude_health_and_count_real_requests():
    def series(body,name):
        return int(next(x.rsplit(' ',1)[1] for x in body.splitlines() if x.startswith(name)))
    before=client.get('/api/metrics').text
    b=series(before,'game_business_request_duration_seconds_count ')
    assert client.get('/api/health').status_code==200
    assert client.get('/api/metrics').status_code==200
    after=client.get('/api/metrics').text
    assert series(after,'game_business_request_duration_seconds_count ')==b
    code,token=create()
    assert get(f'/rooms/{code}',token).status_code==200
    after=client.get('/api/metrics').text
    assert series(after,'game_business_request_duration_seconds_count ')>=b+2
    assert 'game_business_request_duration_seconds_bucket{le="+Inf"}' in after
    assert client.get('/api/live').status_code==200 and client.get('/api/ready').status_code==200
def test_operations_requires_configured_admin_token(monkeypatch):
    monkeypatch.delenv('OPERATIONS_TOKEN',raising=False)
    assert client.get('/api/operations').status_code==503
    monkeypatch.setenv('OPERATIONS_TOKEN','test-operations-secret')
    assert client.get('/api/operations').status_code==401
    assert client.get('/api/operations',headers={'Authorization':'Bearer wrong'}).status_code==401
    r=client.get('/api/operations',headers={'Authorization':'Bearer test-operations-secret'})
    assert r.status_code==200 and r.json()['mode']=='local' and r.json()['rps'] is None
    assert 'token' not in r.text and 'clue' not in r.text
def test_operations_time_window_and_prometheus_failure_are_safe(monkeypatch):
    monkeypatch.setenv('OPERATIONS_TOKEN','test-admin-secret')
    monkeypatch.setenv('PROMETHEUS_URL','http://127.0.0.1:1')
    main._operations_cache.clear()
    import pytest
    from fastapi import HTTPException, Response
    with pytest.raises(HTTPException) as exc: main.operations(Response(), authorization='Bearer 错误')
    assert exc.value.status_code==401
    r=client.get('/api/operations?window=15m',headers={'Authorization':'Bearer test-admin-secret'})
    assert r.status_code==200 and r.json()['window']=='15m'
    assert r.json()['prometheus']=='连接失败' and r.json()['rps'] is None and r.json()['series']=={}
    assert r.headers['cache-control']=='no-store'
    assert client.get('/api/operations?window=1y',headers={'Authorization':'Bearer test-admin-secret'}).status_code==422
    main._operations_cache.clear()
