import json
from sqlalchemy.orm import Session
from test_game import create, get, join, post, role, close_database
import forensics
import forensics_workerfix
import main
import stereo_locator_v2_fusion


def test_fusion_worker_privacy_dedup_and_original_mode():
    code,a=create();b=join(code,'同伴');role(code,a,'listener');role(code,b,'staff')
    params={'start':0,'end':8,'method':'auto_fusion'}
    assert post(f'/rooms/{code}/analysis',params,b).status_code==403
    assert post(f'/rooms/{code}/analysis',{**params,'end':7},a).status_code==422
    response=post(f'/rooms/{code}/analysis',params,a);assert response.status_code==200,response.text
    task=response.json();assert task['params']['locator_version']==stereo_locator_v2_fusion.VERSION
    assert post(f'/rooms/{code}/analysis',params,a).json()['id']==task['id']
    assert get(f'/rooms/{code}/analysis/{task["id"]}',b).status_code==404
    assert forensics.run_once()
    result=get(f'/rooms/{code}/analysis/{task["id"]}',a).json()
    assert result['status']=='succeeded' and result['result']['locator']['version']==stereo_locator_v2_fusion.VERSION
    assert any(x['channel']=='right' and abs(x['frequency_hz']-2400)<20 for x in result['result']['locator']['candidates'])
    assert all(x['source'] in ('original','gain_adjusted') for x in result['result']['locator']['candidates'])
    assert get(f'/rooms/{code}/analysis/{task["id"]}/audio',a).status_code==200
    assert post(f'/rooms/{code}/analysis/{task["id"]}/publish',{},a).status_code==200
    assert get(f'/rooms/{code}/analysis/{task["id"]}',b).status_code==200
    # Existing auto mode is a distinct v1 job and remains supported.
    old=post(f'/rooms/{code}/analysis',{'start':0,'end':8,'method':'auto'},a).json()
    assert old['id']!=task['id'] and old['params']['locator_version']=='stereo-locator-v1'
    assert forensics.run_once()
    assert get(f'/rooms/{code}/analysis/{old["id"]}',a).json()['result']['locator']['version']=='stereo-locator-v1'


def test_workerfix_fusion_and_unknown_version_failure():
    code,a=create();role(code,a,'listener')
    params={'start':0,'end':8,'method':'auto_fusion'}
    task=post(f'/rooms/{code}/analysis',params,a).json()
    assert forensics_workerfix.run_once()
    assert get(f'/rooms/{code}/analysis/{task["id"]}',a).json()['status']=='succeeded'
    code2,a2=create();role(code2,a2,'listener')
    task2=post(f'/rooms/{code2}/analysis',params,a2).json()
    with Session(main.engine) as db:
        row=db.get(main.AnalysisTask,task2['id']);value=json.loads(row.params)
        value['locator_version']='unknown-version';row.params=json.dumps(value);db.commit()
    assert forensics.run_once()
    failed=get(f'/rooms/{code2}/analysis/{task2["id"]}',a2).json()
    assert failed['status']=='failed' and '版本不匹配' in failed['error']
