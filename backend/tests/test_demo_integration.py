"""Exercise paired reference example through authenticated API and real worker."""
import hashlib
import numpy as np
import pytest
from test_game import create,get,post,role,close_database
import main,forensics,forensics_workerfix,demo_case

def setup_room():
 code,token=create();assert role(code,token,'listener').status_code==200
 return code,token

def queue(code,token,sample,mode):
 r=post(f'/rooms/{code}/analysis',{'start':0,'end':8,'method':mode,'sample':sample},token)
 assert r.status_code==200,r.text
 return r.json()

def result(code,token,task,worker=forensics):
 assert worker.run_once()
 r=get(f'/rooms/{code}/analysis/{task["id"]}',token).json()
 assert r['status']=='succeeded',r.get('error')
 return r

def test_signal_and_paired_background_pcm():
 from stereo_locator_adaptive import read_audio
 info=demo_case.metadata();s,rate=read_audio(demo_case.audio('demo_signal'));b,_=read_audio(demo_case.audio('demo_background'));q=info['truth'];a=int(q['start']*rate);z=int(q['end']*rate);ch=('left','right').index(q['channel'])
 snr=20*np.log10(np.sqrt(np.mean((s[a:z,ch]-b[a:z,ch])**2))/np.sqrt(np.mean(b[a:z,ch]**2)))
 assert s.shape==b.shape==(8*rate,2) and abs(snr-(-25))<.15
 assert hashlib.sha256(demo_case.audio('demo_signal')).hexdigest()==info['signal_sha256']
 assert hashlib.sha256(demo_case.audio('demo_background')).hexdigest()==info['background_sha256']
 assert q['channel']=='right' and q['frequency_end_hz']<q['frequency_start_hz']

def test_reference_matching_requires_channel_and_direction():
 q=demo_case.metadata()['truth'];t=np.linspace(q['start'],q['end'],65)
 f=np.linspace(q['frequency_start_hz'],q['frequency_end_hz'],65)
 c={'channel':q['channel'],'start':q['start'],'end':q['end'],'track':{'times':t.tolist(),'frequencies':f.tolist()}}
 assert demo_case.matches_reference(c,q)
 assert not demo_case.matches_reference({**c,'channel':'left'},q)
 assert not demo_case.matches_reference({**c,'track':{'times':t.tolist(),'frequencies':f[::-1].tolist()}},q)
 assert not demo_case.matches_reference({**c,'is_old_guard':True},q)

def test_demo_requires_l1_permission():
 code,token=setup_room()
 assert get(f'/rooms/{code}/analysis-demo').status_code in (401,403)
 assert get(f'/rooms/{code}/clues/L1/audio?sample=demo_signal').status_code in (401,403)

def test_demo_comparison_real_end_to_end():
 code,token=setup_room();meta=get(f'/rooms/{code}/analysis-demo',token)
 assert meta.status_code==200 and meta.json()['truth']['channel']=='right'
 r=get(f'/rooms/{code}/clues/L1/audio?sample=demo_signal',token);assert r.status_code==200 and r.content==demo_case.audio('demo_signal')
 invalid=post(f'/rooms/{code}/analysis',{'start':0,'end':8,'method':'auto_weak90','sample':'nope'},token);assert invalid.status_code==422
 baseline=queue(code,token,'demo_signal','auto_track_group');enhanced=queue(code,token,'demo_signal','auto_weak90')
 before=result(code,token,baseline);after=result(code,token,enhanced)
 assert before['result']['demo_assessment']['matched'] is False
 assert after['result']['demo_assessment']['matched'] is True
 assert len(before['result']['locator']['candidates'])==0 and len(after['result']['locator']['candidates'])==1
 c=after['result']['locator']['candidates'][0];assert c['channel']=='right' and len(c['track']['times'])>=5
 assert len(c['track']['times'])==len(c['track']['frequencies'])
 assert set(after['result']['channel_heatmaps'])=={'left','right'}
 assert post(f'/rooms/{code}/analysis/{enhanced["id"]}/publish',{},token).status_code==409
 bg=queue(code,token,'demo_background','auto_weak90');control=result(code,token,bg)
 assert len(control['result']['locator']['candidates'])==0 and 'demo_assessment' not in control['result']
 print('DEMO_E2E_OK baseline=miss enhanced=hit background_reminders=0 track=real publish_blocked=1',flush=True)

@pytest.mark.parametrize('worker',[forensics,forensics_workerfix])
def test_worker_uses_requested_sample(worker,monkeypatch):
 from weak90_runtime import entry
 code,token=setup_room();task=queue(code,token,'demo_background','auto_weak90');expected=demo_case.audio('demo_background')
 def fake(raw):
  assert raw==expected
  return {'version':entry.VERSION,'candidates':[],'experimental':True}
 monkeypatch.setattr(entry,'locate',fake)
 r=result(code,token,task,worker)
 assert r['params']['content_sha256']==hashlib.sha256(expected).hexdigest()
