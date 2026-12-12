"""Latest experimental locator through API, queue and worker."""
import pytest
from test_game import create,get,post,role,close_database
import forensics,forensics_workerfix
from weak90_runtime import entry

def submit():
    code,token=create();assert role(code,token,'listener').status_code==200
    bad=post(f'/rooms/{code}/analysis',{'start':0,'end':7,'method':'auto_weak90'},token)
    assert bad.status_code==422
    response=post(f'/rooms/{code}/analysis',{'start':0,'end':8,'method':'auto_weak90'},token)
    assert response.status_code==200,response.text
    return code,token,response.json()

def test_weak90_real_api_worker():
    code,token,task=submit()
    assert task['params']['locator_version']==entry.VERSION
    assert forensics.run_once()
    result=get(f'/rooms/{code}/analysis/{task["id"]}',token).json()
    assert result['status']=='succeeded',result.get('error')
    loc=result['result']['locator']
    assert loc['version']==entry.VERSION and loc['experimental'] and len(loc['candidates'])<=3
    for c in loc['candidates']:
        assert 0<=c['start']<c['end']<=8 and c['channel'] in ('left','right') and c['frequency_hz']>0
    print('WEAK90_REAL_WORKER_OK',len(loc['candidates']),'candidates',flush=True)

@pytest.mark.parametrize('worker',[forensics,forensics_workerfix])
def test_weak90_both_worker_routes(worker,monkeypatch):
    code,token,task=submit()
    monkeypatch.setattr(entry,'locate',lambda raw:{'version':entry.VERSION,'candidates':[],'experimental':True})
    assert worker.run_once()
    result=get(f'/rooms/{code}/analysis/{task["id"]}',token).json()
    assert result['status']=='succeeded',result.get('error')
    assert result['result']['locator']['version']==entry.VERSION

def test_weak90_image_includes_bundle():
    from pathlib import Path
    backend=Path(__file__).resolve().parents[1]
    assert 'scikit-learn==1.7.2' in (backend/'requirements.txt').read_text(encoding='utf8')
    for name in ('Dockerfile','Dockerfile.workerfix'):
        assert 'COPY weak90_runtime ./weak90_runtime' in (backend/name).read_text(encoding='utf8')
