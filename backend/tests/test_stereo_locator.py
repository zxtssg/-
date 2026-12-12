import io
import wave

import numpy as np
import pytest
from test_game import create, get, join, post, role
import forensics
import main
from stereo_locator import VERSION, locate


def wav(channels, rate=22050):
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(channels.shape[1]); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes((np.clip(channels,-1,1)*32767).astype('<i2').tobytes())
    return out.getvalue()


def test_original_and_swapped_channels():
    raw=main.sound()
    with wave.open(io.BytesIO(raw),'rb') as w:
        samples=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').reshape(-1,2).astype(float)/32768
    for audio,channel in ((raw,'right'),(wav(samples[:,::-1]),'left')):
        result=locate(audio)
        hit=next(x for x in result['candidates'] if abs(x['frequency_hz']-2400)<20)
        assert hit['channel']==channel and 3.8<hit['start']<4.2 and 5.8<hit['end']<6.2
        assert hit['support_frames']>=4 and 0<=hit['score']<=1


def test_silence_shared_tone_limits_and_invalid_format():
    t=np.arange(22050*2)/22050
    common=.1*np.sin(2*np.pi*777*t)
    assert locate(wav(np.column_stack((common,common))))['candidates']==[]
    assert locate(wav(np.zeros((44100,2))))['candidates']==[]
    assert locate(main.sound(),limit=0)['candidates']==[]
    with pytest.raises(ValueError,match='双声道'):
        locate(wav(common[:,None]))


def test_auto_job_permissions_dedup_and_worker():
    code,a=create(); b=join(code,'同伴'); role(code,a,'listener'); role(code,b,'staff')
    payload={'start':0,'end':8,'method':'auto'}
    assert post(f'/rooms/{code}/analysis',payload,b).status_code==403
    assert post(f'/rooms/{code}/analysis',{'start':1,'end':8,'method':'auto'},a).status_code==422
    r=post(f'/rooms/{code}/analysis',payload,a); assert r.status_code==200, r.text
    task=r.json(); assert task['params']['locator_version']==VERSION
    assert post(f'/rooms/{code}/analysis',payload,a).json()['id']==task['id']
    assert get(f'/rooms/{code}/analysis/{task["id"]}',b).status_code==404
    assert forensics.run_once()
    done=get(f'/rooms/{code}/analysis/{task["id"]}',a).json()
    assert done['status']=='succeeded'
    assert any(abs(x['frequency_hz']-2400)<20 and x['channel']=='right' for x in done['result']['locator']['candidates'])
    assert get(f'/rooms/{code}/analysis/{task["id"]}/audio',a).status_code==200
    assert post(f'/rooms/{code}/analysis/{task["id"]}/publish',{},a).status_code==200
    assert get(f'/rooms/{code}/analysis/{task["id"]}',b).status_code==200


def test_workerfix_can_run_auto_job():
    import forensics_workerfix
    code,a=create(); role(code,a,'listener')
    task=post(f'/rooms/{code}/analysis',{'start':0,'end':8,'method':'auto'},a).json()
    assert forensics_workerfix.run_once()
    done=get(f'/rooms/{code}/analysis/{task["id"]}',a).json()
    assert done['status']=='succeeded' and done['result']['locator']['version']==VERSION
