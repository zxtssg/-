"""Local isolated microbenchmark; no API load or artificial delays."""
import os,sys,json,time,platform,statistics
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
os.environ['AUTO_CREATE_SCHEMA']='0';os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
import main,forensics
def measure(fn):
    wall=time.perf_counter();cpu=time.process_time();v=fn();return v,{'wall_seconds':time.perf_counter()-wall,'cpu_seconds':time.process_time()-cpu}
main.sound.cache_clear();audio,cold_audio=measure(main.sound);_,hot_audio=measure(main.sound)
cold,cold_analyse=measure(lambda:forensics.analyse(audio,4,6,'right'));_,serialize=measure(lambda:json.dumps(cold[0]));hot=[]
for _ in range(5):
    _,m=measure(lambda:forensics.analyse(audio,4,6,'right'));hot.append(m)
try:
    import psutil
    rss=psutil.Process().memory_info().rss
except ImportError:rss=None
result={'recorded_at_utc':datetime.now(timezone.utc).isoformat(),'machine':platform.platform(),'cpu':platform.processor(),'python':platform.python_version(),'mode':'isolated algorithm microbenchmark','sample':{'start':4,'end':6,'method':'right','audio_bytes':len(audio),'algorithm':forensics.VERSION},'cold_audio_generation':cold_audio,'cached_audio_access':hot_audio,'cold_analyse':cold_analyse,'result_json_serialization':serialize,'hot_analyse_runs':hot,'hot_analyse_median_wall_seconds':statistics.median(x['wall_seconds'] for x in hot),'process_rss_bytes_at_end':rss,'not_measured':['database io','queue wait','end-to-end latency','multi-worker throughput','CPU utilization over time'],'note':'Direct repeated algorithm calls are microbenchmark samples, not production requests; no sleeps or synthetic CPU work.'}
path=ROOT/'experiments'/'audio_microbenchmark.json';path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps(result,ensure_ascii=False,indent=2))
