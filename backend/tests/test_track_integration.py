import sys
from pathlib import Path
import numpy as np
import pytest
from test_game import create, get, post, role
import forensics,forensics_workerfix,main
import stereo_track_runtime as runtime

ROOT=Path(__file__).resolve().parents[2]
EXP=ROOT/'experiments'
sys.path[:0]=[str(EXP/'adaptive_study/review_unified_20261211/event_group_20261211/candidate35_experiment'),
              str(EXP/'adaptive_study/review_unified_20261211/event_group_20261211'),
              str(EXP/'adaptive_study/review_unified_20261211'),
              str(EXP/'adaptive_study/diagnosis_targeted_20261211'),str(EXP)]
import evaluate_targeted as reference
import event_detector as reference_group
import modified_detector as reference35
import joblib

@pytest.mark.parametrize('mode',['auto_track_group','auto_track_35'])
def test_packaged_runtime_matches_research_pipeline(mode):
    raw=main.sound();old_module=reference.d
    try:
        if mode=='auto_track_35':reference.d=reference35
        model=joblib.load(EXP/'adaptive_study/diagnosis_targeted_20261211/ranker.joblib')
        base,old,broad=reference.features_for_raw(raw,model)
        pool=reference_group.merge_candidates(old,broad,model)
        expected=reference_group.group_events(base,pool,.9709348787600298)
        actual=runtime.locate(raw,mode)['candidates']
        assert len(actual)==len(expected)
        for got,event in zip(actual,expected):
            c=event['representative'];assert got['channel']==c['channel']
            assert got['start']==pytest.approx(c['start']) and got['end']==pytest.approx(c['end'])
            assert got['member_count']==len(event['members'])
    finally:reference.d=old_module

@pytest.mark.parametrize('method,worker',[('auto_track_group',forensics),('auto_track_35',forensics_workerfix)])
def test_page_api_worker_pipeline(method,worker):
    code,token=create();role(code,token,'listener')
    assert post(f'/rooms/{code}/analysis',{'start':0,'end':7,'method':method},token).status_code==422
    resp=post(f'/rooms/{code}/analysis',{'start':0,'end':8,'method':method},token);assert resp.status_code==200,resp.text
    task=resp.json();assert worker.run_once()
    result=get(f'/rooms/{code}/analysis/{task["id"]}',token).json()
    assert result['status']=='succeeded',result.get('error')
    loc=result['result']['locator'];assert loc['experimental'] and loc['version']==task['params']['locator_version']
    assert loc['candidate_frequency_hz']==(35 if method=='auto_track_35' else 150)
    assert len(loc['candidates'])<=3

def test_container_recipes_include_track_runtime():
    for name in ('Dockerfile','Dockerfile.workerfix'):
        text=(ROOT/'backend'/name).read_text(encoding='utf8')
        assert 'stereo_track_*.py' in text and 'stereo_track_models.json' in text and 'stereo_locator_adaptive.py' in text
