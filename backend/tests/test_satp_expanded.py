from pathlib import Path
import sys
import io
import wave
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'experiments'))
from evaluate_satp_expanded import add_target, RATE
from compare_satp_fusion import merge, paired
import stereo_locator
import stereo_locator_v2
import stereo_locator_v2_fusion


def candidate(hz,start=1,end=2,channel='right'):
    return {'frequency_hz':hz,'start':start,'end':end,'channel':channel,'score':.8}


def test_target_injection_is_repeatable_and_one_sided():
    background=np.zeros((8*RATE,2))
    x,label=add_target(background,'source-a',0,'weak')
    y,label2=add_target(background,'source-a',0,'weak')
    assert label==label2 and np.array_equal(x,y)
    idx=0 if label['channel']=='left' else 1
    assert np.any(x[:,idx]) and np.all(x[:,1-idx]==0)
    assert 1<=label['start']<label['end']<8 and 350<=label['frequency_hz']<=4500


def test_fusion_keeps_distinct_candidates_and_bounds_size():
    raw=[candidate(1000),candidate(2000),candidate(3000)]
    adjusted=[candidate(1010),candidate(4000),candidate(5000)]
    result=merge(raw,adjusted,'raw1')
    assert len(result)==3 and [x['frequency_hz'] for x in result]==[1000,2000,4000]
    with pytest.raises(ValueError):merge(raw,adjusted,'invalid')


def test_pairing_rejects_mismatched_samples():
    row={'source':'A','offset_s':0,'condition':'none','level':'weak','truth':{'start':1}}
    a={'source_files':['A.wav'],'cases':[row]}
    b={'source_files':['A.wav'],'cases':[{**row,'offset_s':9}]}
    with pytest.raises(ValueError,match='match exactly'):list(paired(a,b))


def test_runtime_fusion_matches_offline_adjusted_first():
    rate=22050;t=np.arange(8*rate)/rate;rng=np.random.default_rng(123)
    background=rng.normal(0,.02,len(t));x=np.column_stack((background,background))
    x[:,1]+=.02*np.sin(2*np.pi*1830*t)*((t>=3)&(t<5));x[:,1]*=.55
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(rate)
        w.writeframes((np.clip(x,-1,1)*32767).astype('<i2').tobytes())
    raw=out.getvalue();original=stereo_locator.locate(raw);adjusted=stereo_locator_v2.locate(raw)
    expected=merge(original['candidates'],adjusted['candidates'],'adjusted1')
    actual=stereo_locator_v2_fusion.locate(raw)
    assert [{k:v for k,v in c.items() if k!='source'} for c in actual['candidates']]==expected
    assert actual['version']==stereo_locator_v2_fusion.VERSION
    assert stereo_locator_v2_fusion.locate(raw,limit=0)['candidates']==[]
