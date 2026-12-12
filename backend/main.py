from __future__ import annotations
import hashlib, io, json, math, os, secrets, wave, struct, time, hmac
from threading import Lock
from functools import lru_cache
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OMP_NUM_THREADS','1')
from pathlib import Path
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
from typing import Optional, Literal
from fastapi import FastAPI, HTTPException, Header, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, String, Integer, Float, Text, ForeignKey, UniqueConstraint, select, func, text, or_, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session

ROOT = Path(__file__).resolve().parent
CASE = json.loads((ROOT / "case_data" / "broadcast.json").read_text(encoding="utf-8"))
CLUES = {c["id"]: c for c in CASE["clues"]}
def speech_path(audio_id: str) -> Path:
    if os.getenv('ENABLE_PHASE2B_EVIDENCE') == '1' and audio_id.startswith('speech-p2b-') and audio_id.replace('-', '').isalnum():
        path = ROOT / 'case_data' / 'phase2b' / f'{audio_id}.flac'
        if path.is_file(): return path
    if audio_id == 'night-shift-en':
        return ROOT / 'case_data' / 'speech' / 'night-shift-en.wav'
    if os.getenv('ENABLE_PHASE2A_EVIDENCE') == '1' and audio_id.startswith('speech-') and audio_id.replace('-', '').isalnum():
        path = ROOT / 'case_data' / 'phase2a' / f'{audio_id}.wav'
        if path.is_file(): return path
    raise HTTPException(404, '语音证据不存在')
def stft_source_path(audio_id: str) -> Path:
    """Independent WAV source for the instrumented STFT cost experiments."""
    path = ROOT / 'case_data' / 'phase2b_stft' / f'{audio_id}.wav'
    if not path.is_file(): raise HTTPException(404, 'STFT 音频来源不存在')
    return path
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///" + (ROOT / "investigation.sqlite3").as_posix())
engine_options = {'pool_pre_ping': True}
if DATABASE_URL.startswith('sqlite'):
    engine_options['connect_args']={'check_same_thread':False,'timeout':30}
else:
    engine_options.update(pool_size=int(os.getenv('DB_POOL_SIZE','5')),
        max_overflow=int(os.getenv('DB_MAX_OVERFLOW','5')),
        pool_recycle=int(os.getenv('DB_POOL_RECYCLE','1800')))
engine = create_engine(DATABASE_URL, **engine_options)

class Base(DeclarativeBase): pass
def now(): return datetime.now(timezone.utc).isoformat()
def digest(s: str): return hashlib.sha256(s.encode()).hexdigest()

class Room(Base):
    __tablename__ = "rooms"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="investigating")
    created_at: Mapped[str] = mapped_column(String(40), default=now)

class Member(Base):
    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("room_id", "role"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    name: Mapped[str] = mapped_column(String(32))
    role: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    last_active_at: Mapped[Optional[str]] = mapped_column(String(40), default=now, nullable=True)

class Shared(Base):
    __tablename__ = "shared_clues"
    __table_args__ = (UniqueConstraint("room_id", "clue_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    clue_id: Mapped[str] = mapped_column(String(10))
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    x: Mapped[float] = mapped_column(Float, default=40)
    y: Mapped[float] = mapped_column(Float, default=40)
    created_at: Mapped[str] = mapped_column(String(40), default=now)

class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now)

class Note(Base):
    __tablename__ = "notes"
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), primary_key=True)
    body: Mapped[str] = mapped_column(Text, default="")

class Link(Base):
    __tablename__ = "links"
    __table_args__ = (UniqueConstraint("room_id","a","b"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    a: Mapped[str] = mapped_column(String(10))
    b: Mapped[str] = mapped_column(String(10))
    relation: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(200), default="")

class Submission(Base):
    __tablename__ = "submissions"
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    score: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(String(40), default=now)

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import LargeBinary

class AnalysisTask(Base):
    __tablename__='analysis_tasks'
    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey('rooms.id'),index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey('members.id'),index=True)
    clue_id: Mapped[str] = mapped_column(String(10))
    task_type: Mapped[str] = mapped_column(String(20),default='stft',server_default='stft',index=True)
    params: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20),default='pending',index=True)
    created_at: Mapped[str] = mapped_column(String(40),default=now)
    started_at: Mapped[Optional[str]] = mapped_column(String(40),nullable=True)
    finished_at: Mapped[Optional[str]] = mapped_column(String(40),nullable=True)
    lease_until: Mapped[Optional[str]] = mapped_column(String(40),nullable=True)
    worker: Mapped[Optional[str]] = mapped_column(String(100),nullable=True)
    attempts: Mapped[int] = mapped_column(Integer,default=0)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float,nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text,nullable=True)
    result: Mapped[Optional[str]] = mapped_column(Text,nullable=True)
    audio: Mapped[Optional[bytes]] = mapped_column(LargeBinary(length=16777215),nullable=True)
    note: Mapped[str] = mapped_column(Text,default='')
    public: Mapped[int] = mapped_column(Integer,default=0)

class AnalysisInput(BaseModel):
    start: float = Field(ge=0,le=31.75,allow_inf_nan=False)
    end: float = Field(ge=.25,le=32,allow_inf_nan=False)
    method: str
    sample: Literal['case','demo_signal','demo_background'] = 'case'
    audio_id: Optional[str] = Field(default=None,pattern=r'^[a-z0-9-]{1,48}$')
    n_fft: Optional[int] = Field(default=None,ge=128,le=4096)
    hop_length: Optional[int] = Field(default=None,ge=32,le=4096)
    @model_validator(mode='after')
    def valid(self):
        if self.end-self.start<.25 or self.method not in ('mix','left','right','difference','auto','auto_fusion','auto_snr_model','auto_track_group','auto_track_35','auto_track_pair','auto_weak90'): raise ValueError('区间或方法无效')
        if self.method in ('auto','auto_fusion','auto_snr_model','auto_track_group','auto_track_35','auto_track_pair','auto_weak90') and (self.start!=0 or self.end!=8): raise ValueError('自动定位需要扫描完整录音')
        if self.audio_id is None and self.end>8: raise ValueError('内置录音只支持前 8 秒')
        if self.audio_id and self.sample!='case': raise ValueError('自定义音频和演示录音不能同时使用')
        if self.n_fft is not None and self.hop_length is not None and self.hop_length>=self.n_fft: raise ValueError('hop_length 必须小于 n_fft')
        return self

class ASRInput(BaseModel):
    audio_id: str = Field(pattern=r'^[a-z0-9-]{1,48}$')

def task_view(t):
    result=json.loads(t.result) if t.result else None
    return {'id':t.id,'task_id':t.id,'task_type':t.task_type or 'stft','clue_id':t.clue_id,'params':json.loads(t.params),'status':t.status,'created_at':t.created_at,'started_at':t.started_at,'finished_at':t.finished_at,'duration_seconds':t.duration_seconds,'execution_time':t.duration_seconds,'queue_wait_time':(datetime.fromisoformat(t.started_at)-datetime.fromisoformat(t.created_at)).total_seconds() if t.started_at else None,'error':t.error,'note':t.note,'public':bool(t.public),'result':result,'transcription':result.get('transcription') if result else None,'segments':result.get('segments') if result else None,'timestamps':result.get('segments') if result else None,'model_version':result.get('model_version') if result else None,'audio_duration':result.get('audio_duration') if result else None}

def accessible_task(db,m,task_id,write=False):
    t=db.get(AnalysisTask,task_id)
    if not t or t.room_id!=m.room_id or (t.member_id!=m.id and (write or not t.public)): raise HTTPException(404,'报告不存在')
    return t

if os.getenv('AUTO_CREATE_SCHEMA', '1' if engine.dialect.name == 'sqlite' else '0') == '1':
    Base.metadata.create_all(engine)
app = FastAPI(title="另一份线索 API", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173","http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])

@app.on_event('shutdown')
def dispose_database_pool():
    engine.dispose()

if os.getenv('ENABLE_TEST_SHUTDOWN') == '1':
    @app.post('/api/_test/shutdown')
    def test_shutdown_database_pool():
        # Test-only endpoint, never registered in normal application processes.
        engine.dispose()
        return {'ok': True}

# HTTP counters are process-local; unlike queue gauges, these can be summed across replicas.
_http_lock=Lock()
_http_counts={}
_http_duration_sum=0.0
_http_duration_count=0
_business_counts={}
_business_buckets={v:0 for v in (0.005,0.01,0.025,0.05,0.1,0.25,0.5,1.0,2.5,5.0)}
_business_duration_sum=0.0
_business_duration_count=0
_active_requests=0
_game_events={}

def event_kind(method: str, path: str) -> Optional[str]:
    parts=path.strip('/').split('/')
    if len(parts)<4 or parts[:2]!=['api','rooms']: return None
    tail=parts[3:]
    if method=='GET' and tail and tail[0]=='clues': return 'evidence_access'
    if method=='GET' and tail and tail[0]=='speech-evidence': return 'evidence_access'
    if method=='POST' and tail==['role']: return 'role_selected'
    if method=='POST' and tail==['share']: return 'clue_shared'
    if method=='POST' and tail==['analysis']: return 'stft_submitted'
    if method=='POST' and tail==['analysis','asr']: return 'asr_submitted'
    if method=='PUT' and len(tail)==3 and tail[0]=='analysis' and tail[2]=='note': return 'report_saved'
    if method=='POST' and len(tail)==3 and tail[0]=='analysis' and tail[2]=='publish': return 'report_shared'
    if method=='POST' and tail==['submissions']: return 'conclusion_submitted'
    return None
@app.middleware('http')
async def record_http_metrics(request, call_next):
    global _http_duration_sum, _http_duration_count, _business_duration_sum, _business_duration_count, _active_requests
    started=time.perf_counter(); status=500
    with _http_lock: _active_requests+=1
    try:
        response=await call_next(request);status=response.status_code
        if os.getenv('EXPOSE_POD_NAME')=='1' and os.getenv('POD_NAME'): response.headers['X-Pod-Name']=os.environ['POD_NAME']
        return response
    finally:
        duration=time.perf_counter()-started
        method=request.method if request.method in ('GET','POST','PUT','DELETE','PATCH','OPTIONS','HEAD') else 'OTHER'
        key=(method,str(status//100)+'xx')
        with _http_lock:
            _active_requests-=1
            _http_counts[key]=_http_counts.get(key,0)+1
            _http_duration_count+=1
            _http_duration_sum+=duration
            if request.url.path.startswith('/api/rooms'):
                _business_counts[key]=_business_counts.get(key,0)+1
                _business_duration_count+=1;_business_duration_sum+=duration
                for boundary in _business_buckets:
                    if duration<=boundary:_business_buckets[boundary]+=1
            kind=event_kind(method,request.url.path) if status//100==2 else None
            if kind: _game_events[kind]=_game_events.get(kind,0)+1
        if request.url.path.startswith('/api/rooms/'):
            auth=request.headers.get('authorization','')
            if auth.startswith('Bearer '):
                try:
                    cutoff=(datetime.now(timezone.utc)-timedelta(seconds=10)).isoformat()
                    with Session(engine) as db:
                        db.execute(update(Member).where(Member.token_hash==digest(auth[7:]),
                            or_(Member.last_active_at.is_(None),Member.last_active_at<cutoff)).values(last_active_at=now()))
                        db.commit()
                except Exception:
                    pass  # Activity tracking must not change the game response.


class NameInput(BaseModel):
    name: str = Field(min_length=1,max_length=32)
class JoinInput(NameInput):
    code: str = Field(min_length=1,max_length=12)
class RoleInput(BaseModel):
    role: str
class TextInput(BaseModel):
    body: str = Field(max_length=4000)
class ShareInput(BaseModel):
    clue_id: str
class PositionInput(BaseModel):
    x: float = Field(ge=-3000,le=3000)
    y: float = Field(ge=-3000,le=3000)
class LinkInput(BaseModel):
    a: str
    b: str
    relation: str
    reason: str = Field(default="",max_length=200)
class Answer(BaseModel):
    question_id: str
    option_id: str
    clue_id: str
class SubmissionInput(BaseModel):
    answers: list[Answer]

def clean_name(s):
    s = s.strip()
    if not s: raise HTTPException(422,"请输入昵称")
    return s

def membership(db: Session, code: str, authorization: Optional[str]):
    if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401,"请先加入房间")
    m = db.scalar(select(Member).join(Room).where(Room.code == code.upper(), Member.token_hash == digest(authorization[7:])))
    if not m: raise HTTPException(403,"无权访问这个房间")
    return m

def room_for(db, code):
    r = db.scalar(select(Room).where(Room.code == code.upper()))
    if not r: raise HTTPException(404,"房间不存在")
    return r

def begin_locked(db, room=None):
    if engine.dialect.name == "sqlite": db.execute(text("BEGIN IMMEDIATE"))
    elif room: db.execute(select(Room).where(Room.id == room.id).with_for_update())

def shared_ids(db, room_id):
    return set(db.scalars(select(Shared.clue_id).where(Shared.room_id == room_id)).all())

def can_read(db, member, clue_id):
    clue = CLUES.get(clue_id)
    return bool(clue and (clue["role"] == member.role or clue_id in shared_ids(db, member.room_id)))

def clue_view(c):
    return dict(c)

def room_view(db, room, member):
    members = db.scalars(select(Member).where(Member.room_id == room.id).order_by(Member.id)).all()
    return {"code":room.code,"status":room.status,"me":{"id":member.id,"name":member.name,"role":member.role},
            "members":[{"id":m.id,"name":m.name,"role":m.role} for m in members],
            "roles":CASE["roles"],"shared_count":len(shared_ids(db,room.id))}

@app.get('/api/live')
def live(): return {'ok':True}

@app.get('/api/ready')
@app.get("/api/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        conn.execute(text("SELECT id FROM analysis_tasks LIMIT 1"))
    return {"ok":True}

@app.get('/api/metrics', include_in_schema=False)
def metrics():
    # These are database-wide gauges: scrape exactly one API replica (do not sum replicas).
    with Session(engine) as db:
        counts=dict(db.execute(select(AnalysisTask.status,func.count(AnalysisTask.id)).group_by(AnalysisTask.status)).all())
        completed=db.execute(select(AnalysisTask.created_at,AnalysisTask.started_at,AnalysisTask.duration_seconds).where(AnalysisTask.started_at.is_not(None))).all()
        from phase2a_metrics import game_metric_lines
        game_lines=game_metric_lines(db,Room,Member,Shared,Submission,AnalysisTask)
    waits=[]; durations=[]
    for created,started,duration in completed:
        try: waits.append(max(0,(datetime.fromisoformat(started)-datetime.fromisoformat(created)).total_seconds()))
        except (TypeError,ValueError): pass
        if duration is not None: durations.append(duration)
    lines=['# Database-wide gauges. Scrape one replica only.',
        '# TYPE analysis_pending_tasks gauge',f"analysis_pending_tasks {counts.get('pending',0)}",
        '# TYPE analysis_running_tasks gauge',f"analysis_running_tasks {counts.get('running',0)}",
        '# TYPE analysis_failed_tasks gauge',f"analysis_failed_tasks {counts.get('failed',0)}",
        '# TYPE analysis_succeeded_tasks gauge',f"analysis_succeeded_tasks {counts.get('succeeded',0)}",
        '# TYPE analysis_duration_seconds_sum gauge',f'analysis_duration_seconds_sum {sum(durations):.6f}',
        '# TYPE analysis_duration_seconds_count gauge',f'analysis_duration_seconds_count {len(durations)}',
        '# TYPE analysis_queue_wait_seconds_sum gauge',f'analysis_queue_wait_seconds_sum {sum(waits):.6f}',
        '# TYPE analysis_queue_wait_seconds_count gauge',f'analysis_queue_wait_seconds_count {len(waits)}']
    with _http_lock:
        counts_snapshot=dict(_http_counts); http_count=_http_duration_count; http_sum=_http_duration_sum
        business_counts=dict(_business_counts); buckets=dict(_business_buckets); business_count=_business_duration_count; business_sum=_business_duration_sum
        active_requests=_active_requests; events=dict(_game_events)
    lines.extend(['# Process-local HTTP metrics; counters can be summed across replicas.',
        '# TYPE http_requests_total counter'])
    for (method,status_class),count in sorted(counts_snapshot.items()):
        lines.append(f'http_requests_total{{method="{method}",status_class="{status_class}"}} {count}')
    lines.extend(['# TYPE http_request_duration_seconds summary',
        f'http_request_duration_seconds_sum {http_sum:.6f}',
        f'http_request_duration_seconds_count {http_count}'])
    lines.append('# TYPE game_business_requests_total counter')
    for (method,status_class),count in sorted(business_counts.items()):
        lines.append(f'game_business_requests_total{{method="{method}",status_class="{status_class}"}} {count}')
    lines.append('# TYPE game_business_request_duration_seconds histogram')
    for boundary,count in sorted(buckets.items()):
        lines.append(f'game_business_request_duration_seconds_bucket{{le="{boundary}"}} {count}')
    lines.extend([f'game_business_request_duration_seconds_bucket{{le="+Inf"}} {business_count}',
        f'game_business_request_duration_seconds_sum {business_sum:.6f}',f'game_business_request_duration_seconds_count {business_count}'])
    lines.extend(game_lines)
    lines.extend(['# TYPE http_active_requests gauge',f'http_active_requests {active_requests}',
                  '# TYPE game_events_total counter'])
    for kind in ('evidence_access','role_selected','clue_shared','stft_submitted','asr_submitted',
                 'report_saved','report_shared','conclusion_submitted'):
        lines.append(f'game_events_total{{event="{kind}"}} {events.get(kind,0)}')
    from phase2a_telemetry import cgroup_prometheus
    lines.append(cgroup_prometheus().rstrip())
    return Response('\n'.join(lines)+'\n',media_type='text/plain; version=0.0.4')

# Administrator-only, read-only aggregate operations view. No tokens or case data are returned.
_operations_lock=Lock()
_operations_cache={}
@app.get('/api/operations')
def operations(response: Response, window: Literal['15m','30m','1h']='30m', authorization: Optional[str]=Header(default=None)):
    expected=os.getenv('OPERATIONS_TOKEN','')
    supplied=authorization[7:] if authorization and authorization.startswith('Bearer ') else ''
    if not expected: raise HTTPException(503,'监控访问未配置')
    if not supplied or not hmac.compare_digest(supplied.encode('utf8'),expected.encode('utf8')): raise HTTPException(401,'监控访问凭证无效')
    response.headers['Cache-Control']='no-store'
    with _operations_lock:
        cached=_operations_cache.get(window)
        if cached and time.monotonic()<cached['until']: return cached['value']
        with Session(engine) as db:
            counts=dict(db.execute(select(AnalysisTask.status,func.count(AnalysisTask.id)).group_by(AnalysisTask.status)).all())
            avg=db.scalar(select(func.avg(AnalysisTask.duration_seconds)).where(AnalysisTask.status=='succeeded'))
        mode=os.getenv('DEPLOYMENT_MODE','local')
        if mode not in ('local','compose','kubernetes'): mode='unknown'
        result={'mode':mode,'updated_at':now(),'prometheus':'未连接','tasks':{k:counts.get(k,0) for k in ('pending','running','succeeded','failed')},
            'average_duration_seconds':float(avg) if avg is not None else None,
            'api_ready':None,'worker_ready':None,'rps':None,'p95':None,'window':window,'series':{}}
        address=os.getenv('PROMETHEUS_URL','').rstrip('/')
        if address:
            import httpx
            try:
                end=time.time()
                expressions={
                    'rps':'sum(rate(game_business_requests_total{status_class="2xx"}[2m]))',
                    'p95':'histogram_quantile(0.95, sum(rate(game_business_request_duration_seconds_bucket[2m])) by (le))',
                    'pending':'max(analysis_pending_tasks)'}
                with httpx.Client(timeout=2.0,trust_env=False) as client:
                    for name,query in expressions.items():
                        response=client.get(address+'/api/v1/query_range',params={'query':query,'start':int(end-{'15m':900,'30m':1800,'1h':3600}[window]),'end':int(end),'step':60})
                        response.raise_for_status();payload=response.json()
                        if payload.get('status')!='success': raise ValueError('Prometheus query failed')
                        rows=payload.get('data',{}).get('result',[])
                        points=[]
                        if rows:
                            for timestamp,value in rows[0].get('values',[]):
                                try:
                                    value=float(value)
                                    if math.isfinite(value): points.append([float(timestamp),value])
                                except (TypeError,ValueError): pass
                        result['series'][name]=points
                        if name in ('rps','p95') and points:result[name]=points[-1][1]
                result['prometheus']='已连接'
            except Exception:
                result['prometheus']='连接失败';result['series']={};result['rps']=None;result['p95']=None
        _operations_cache[window]={'until':time.monotonic()+10,'value':result}
        return result

# Read-only queue view for the autoscaling controller. Same bearer token as the
# operations view; never returns room codes, member tokens or case content.
@lru_cache(maxsize=512)
def _queue_input_features(task_type: str, params_json: str):
    params=json.loads(params_json)
    if task_type=='asr':
        features={'audio_id':params.get('audio_id')}
        try:
            from phase2a_telemetry import wav_features
            features.update(wav_features(speech_path(params['audio_id'])))
        except Exception:
            features.setdefault('audio_duration_seconds',None)
        return features
    start=float(params.get('start') or 0); end=float(params.get('end') or 0)
    return {'audio_id':params.get('audio_id'),'analysis_start_seconds':start,
            'analysis_end_seconds':end,'analysis_interval_seconds':max(0.0,end-start),
            'n_fft':params.get('n_fft'),'hop_length':params.get('hop_length'),
            'analysis_method':params.get('method')}

@app.get('/api/ops/queue')
def ops_queue(response: Response, limit: int = 500, authorization: Optional[str]=Header(default=None)):
    expected=os.getenv('OPERATIONS_TOKEN','')
    supplied=authorization[7:] if authorization and authorization.startswith('Bearer ') else ''
    if not expected: raise HTTPException(503,'监控访问未配置')
    if not supplied or not hmac.compare_digest(supplied.encode('utf8'),expected.encode('utf8')): raise HTTPException(401,'监控访问凭证无效')
    response.headers['Cache-Control']='no-store'
    moment=datetime.now(timezone.utc)
    with Session(engine) as db:
        rows=db.execute(select(AnalysisTask.id,AnalysisTask.task_type,AnalysisTask.status,
            AnalysisTask.created_at,AnalysisTask.started_at,AnalysisTask.params).where(
            AnalysisTask.status.in_(['pending','running'])).order_by(AnalysisTask.created_at).limit(limit)).all()
    tasks=[]
    for row in rows:
        created=datetime.fromisoformat(row.created_at)
        started=datetime.fromisoformat(row.started_at) if row.started_at else None
        item={'task_id':row.id,'task_type':row.task_type or 'stft','status':row.status,
              'created_at':row.created_at,'started_at':row.started_at,
              'wait_seconds':max(0.0,(min(moment,started) if started else moment).timestamp()-created.timestamp()),
              'elapsed_seconds':max(0.0,(moment-started).total_seconds()) if started else 0.0,
              'input':_queue_input_features(row.task_type or 'stft',row.params)}
        tasks.append(item)
    queues={}
    for kind in ('stft','asr'):
        subset=[t for t in tasks if t['task_type']==kind]
        pending=[t for t in subset if t['status']=='pending']
        queues[kind]={'pending':len(pending),'running':sum(1 for t in subset if t['status']=='running'),
                      'oldest_pending_wait_seconds':max((t['wait_seconds'] for t in pending),default=0.0)}
    return {'updated_at':moment.isoformat(),'tasks':tasks,'queues':queues,
            'truncated':len(tasks)>=limit,'limit':limit}

@app.post("/api/rooms")
def create_room(data: NameInput):
    name=clean_name(data.name)
    token=secrets.token_urlsafe(32)
    with Session(engine) as db:
        for _ in range(10):
            code=secrets.token_hex(4).upper()
            if not db.scalar(select(Room).where(Room.code==code)): break
        room=Room(code=code); db.add(room); db.flush()
        db.add(Member(room_id=room.id,name=name,token_hash=digest(token)))
        db.commit()
    return {"code":code,"token":token}

@app.post("/api/rooms/join")
def join_room(data: JoinInput):
    name=clean_name(data.name); token=secrets.token_urlsafe(32)
    with Session(engine) as db:
        begin_locked(db)
        room=room_for(db,data.code)
        if engine.dialect.name != "sqlite": db.refresh(room,with_for_update=True)
        if room.status=="revealed": raise HTTPException(409,"案件已经揭晓")
        members=db.scalars(select(Member.id).where(Member.room_id==room.id).with_for_update()).all()
        if len(members)>=3: raise HTTPException(409,"房间已满")
        db.add(Member(room_id=room.id,name=name,token_hash=digest(token))); db.commit()
        return {"code":room.code,"token":token}

@app.get("/api/rooms/{code}")
def get_room(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); return room_view(db,room_for(db,code),m)

@app.post("/api/rooms/{code}/role")
def choose_role(code: str, data: RoleInput, authorization: Optional[str]=Header(default=None)):
    if data.role not in CASE["roles"]: raise HTTPException(422,"身份不存在")
    with Session(engine) as db:
        begin_locked(db)
        m=membership(db,code,authorization)
        if engine.dialect.name != "sqlite":
            db.execute(select(Room).where(Room.id==m.room_id).with_for_update())
            db.refresh(m,with_for_update=True)
        if m.role:
            if m.role==data.role: return {"role":m.role}
            raise HTTPException(409,"身份已锁定")
        if db.scalar(select(Member).where(Member.room_id==m.room_id,Member.role==data.role).with_for_update()): raise HTTPException(409,"该身份已被选择")
        m.role=data.role; db.commit(); return {"role":data.role}

@app.get("/api/rooms/{code}/clues")
def mine(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if not m.role: raise HTTPException(403,"请先选择身份")
        shared=shared_ids(db,m.room_id)
        return [{**clue_view(c),"shared":c["id"] in shared} for c in CASE["clues"] if c["role"]==m.role]

@app.get("/api/rooms/{code}/clues/{clue_id}")
def get_clue(code: str, clue_id: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if not can_read(db,m,clue_id): raise HTTPException(404,"线索不存在")
        return clue_view(CLUES[clue_id])

@lru_cache(maxsize=1)
def sound():
    # Original synthesized signal: three knocks, a bell and a little radio hiss.
    rate=22050; duration=8
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        frames=[]
        for i in range(rate*duration):
            t=i/rate; v=0.004*math.sin(i*37.7)
            for start in (1.0,1.45,1.9):
                dt=t-start
                if 0<=dt<0.17: v+=0.45*math.exp(-dt*28)*math.sin(2*math.pi*125*dt)
            dt=t-2.65
            if 0<=dt<2.4: v+=0.25*math.exp(-dt*2.1)*(math.sin(2*math.pi*1050*dt)+.35*math.sin(2*math.pi*1575*dt))
            frames.append(struct.pack("<h",int(max(-1,min(1,v))*32767)))
        w.writeframes(b"".join(frames))
    # Keep the original knocks and bell; embed a real, localised right-channel tone.
    import numpy as np
    with wave.open(io.BytesIO(out.getvalue()), 'rb') as src:
        mono=np.frombuffer(src.readframes(src.getnframes()),dtype='<i2').astype(np.float64)/32768
    t=np.arange(len(mono))/rate
    tone=np.where((t>=4)&(t<6),0.12*np.sin(2*np.pi*2400*t),0)
    stereo=np.column_stack((mono,mono+tone))
    result=io.BytesIO()
    with wave.open(result,'wb') as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(rate)
        w.writeframes((np.clip(stereo,-1,1)*32767).astype('<i2').tobytes())
    return result.getvalue()

def sample_sound(sample='case'):
    if sample=='case': return sound()
    from demo_case import audio as demo_audio
    return demo_audio(sample)

@app.get('/api/rooms/{code}/analysis-demo')
def analysis_demo(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if not can_read(db,m,'L1'): raise HTTPException(403,'无权查看演示录音')
    from demo_case import reference
    return reference()

@app.get("/api/rooms/{code}/clues/{clue_id}/audio")
def audio(code: str, clue_id: str, sample: Literal['case','demo_signal','demo_background']='case', authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if clue_id!="L1" or not can_read(db,m,clue_id): raise HTTPException(404,"录音不存在")
    return Response(sample_sound(sample), media_type="audio/wav",headers={"Cache-Control":"no-store"})

@app.get("/api/rooms/{code}/clues/{clue_id}/image")
def evidence_image(code: str, clue_id: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if clue_id!="E3" or not can_read(db,m,clue_id): raise HTTPException(404,"图片不存在")
    return Response((ROOT / "case_data" / "side-door.svg").read_bytes(),media_type="image/svg+xml",headers={"Cache-Control":"no-store"})

@app.get("/api/rooms/{code}/notes")
def get_note(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); n=db.get(Note,m.id)
        return {"body":n.body if n else ""}

@app.put("/api/rooms/{code}/notes")
def save_note(code: str, data: TextInput, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); n=db.get(Note,m.id)
        if not n: n=Note(member_id=m.id); db.add(n)
        n.body=data.body; db.commit(); return {"saved":True}

@app.post("/api/rooms/{code}/share")
def share(code: str, data: ShareInput, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        begin_locked(db); m=membership(db,code,authorization)
        if engine.dialect.name != "sqlite": db.execute(select(Room).where(Room.id==m.room_id).with_for_update())
        c=CLUES.get(data.clue_id)
        if not c or c["role"]!=m.role: raise HTTPException(403,"不能公开其他身份的线索")
        old=db.scalar(select(Shared).where(Shared.room_id==m.room_id,Shared.clue_id==data.clue_id).with_for_update())
        if not old:
            n=db.scalar(select(func.count(Shared.id)).where(Shared.room_id==m.room_id))
            db.add(Shared(room_id=m.room_id,clue_id=data.clue_id,member_id=m.id,x=45+(n%3)*225,y=40+(n//3)*210)); db.commit()
        return {"shared":True}

@app.get("/api/rooms/{code}/board")
def board(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        shares=db.scalars(select(Shared).where(Shared.room_id==m.room_id).order_by(Shared.id)).all()
        cards=[]
        for s in shares:
            owner=db.get(Member,s.member_id)
            if s.clue_id.startswith(('F','A')):
                t=db.get(AnalysisTask,int(s.clue_id[1:]))
                if not t or not t.public or t.room_id!=m.room_id: continue
                res=json.loads(t.result)
                params=json.loads(t.params)
                if t.task_type=='asr':
                    transcription=res.get('transcription','')
                    card={'id':s.clue_id,'type':'report','title':'语音识别报告 #'+str(t.id),'summary':transcription[:180],'source':'值班录音 / Whisper '+str(res.get('model_version','')),'time':t.finished_at,'content':transcription+'\n调查备注：'+t.note,'spectrum':[]}
                    cards.append({**card,"x":s.x,"y":s.y,"shared_by":owner.name,"shared_role":owner.role,"shared_at":s.created_at})
                    continue
                peaks=', '.join(str(p['hz'])+' Hz' for p in res['peaks'][:4])
                rows=res.get('heatmap',[])
                bands=[max((max(row,default=0) for row in rows[i:i+4]),default=0) for i in range(0,len(rows),4)]
                scale=max(bands,default=0) or 1
                spectrum=[round(v/scale,4) for v in bands]
                card={'id':s.clue_id,'type':'report','title':'声学分析报告 #'+str(t.id),'summary':'频率峰值：'+peaks,'source':'最后一段节目 / '+params['method'],'time':t.finished_at,'content':f"区间 {params['start']}–{params['end']} 秒；频率峰值：{peaks}。\n调查备注：{t.note}",'spectrum':spectrum}
            else: card=clue_view(CLUES[s.clue_id])
            cards.append({**card,"x":s.x,"y":s.y,"shared_by":owner.name,"shared_role":owner.role,"shared_at":s.created_at})
        links=db.scalars(select(Link).where(Link.room_id==m.room_id)).all()
        messages=db.scalars(select(Message).where(Message.room_id==m.room_id).order_by(Message.id)).all()
        return {"cards":cards,"links":[{"id":l.id,"a":l.a,"b":l.b,"relation":l.relation,"reason":l.reason} for l in links],
                "messages":[{"id":msg.id,"body":msg.body,"name":db.get(Member,msg.member_id).name,"role":db.get(Member,msg.member_id).role,"created_at":msg.created_at} for msg in messages],
                "required":{x:x in {s.clue_id for s in shares} for x in ["L1","E1","R1"]}}

@app.put("/api/rooms/{code}/board/{clue_id}/position")
def position(code: str, clue_id: str, data: PositionInput, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        s=db.scalar(select(Shared).where(Shared.room_id==m.room_id,Shared.clue_id==clue_id))
        if not s: raise HTTPException(404,"证据不存在")
        s.x=data.x; s.y=data.y; db.commit(); return {"saved":True}

@app.post("/api/rooms/{code}/links")
def add_link(code: str, data: LinkInput, authorization: Optional[str]=Header(default=None)):
    if data.a==data.b or data.relation not in ["support","contradict"]: raise HTTPException(422,"请选择两张不同证据及关系")
    with Session(engine) as db:
        begin_locked(db); m=membership(db,code,authorization)
        if engine.dialect.name != "sqlite": db.execute(select(Room).where(Room.id==m.room_id).with_for_update())
        ids=shared_ids(db,m.room_id)
        if data.a not in ids or data.b not in ids: raise HTTPException(403,"只能关联公开证据")
        a,b=sorted([data.a,data.b])
        old=db.scalar(select(Link).where(Link.room_id==m.room_id,Link.a==a,Link.b==b).with_for_update())
        if old: raise HTTPException(409,"这两条证据已经关联")
        link=Link(room_id=m.room_id,a=a,b=b,relation=data.relation,reason=data.reason.strip()); db.add(link); db.commit(); return {"id":link.id}

@app.delete("/api/rooms/{code}/links/{link_id}")
def delete_link(code: str,link_id: int,authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); link=db.get(Link,link_id)
        if not link or link.room_id!=m.room_id: raise HTTPException(404,"关联不存在")
        db.delete(link); db.commit(); return {"deleted":True}

@app.post("/api/rooms/{code}/messages")
def message(code: str, data: TextInput, authorization: Optional[str]=Header(default=None)):
    body=data.body.strip()
    if not body: raise HTTPException(422,"请输入留言")
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if not m.role: raise HTTPException(403,"请先选择身份")
        item=Message(room_id=m.room_id,member_id=m.id,body=body); db.add(item); db.commit()
        return {"id":item.id}

def valid_forensic_report(db, room_id, clue_id):
    if not clue_id.startswith('F') or not clue_id[1:].isdigit(): return False
    t=db.get(AnalysisTask,int(clue_id[1:]))
    if not t or t.room_id!=room_id or not t.public or t.status!='succeeded' or not t.result: return False
    params=json.loads(t.params); result=json.loads(t.result)
    return params['method'] in ('right','difference') and any(abs(p['hz']-2400)<20 and p['magnitude']>0.005 for p in result['peaks'])

@app.get("/api/rooms/{code}/questions")
def questions(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); ids=shared_ids(db,m.room_id)
        return {"unlocked":all(x in ids for x in ["L1","E1","R1"]),
                "questions":[{"id":q["id"],"title":q["title"],"options":q["options"]} for q in CASE["questions"]]}

@app.post("/api/rooms/{code}/submissions")
def submit(code: str, data: SubmissionInput, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); ids=shared_ids(db,m.room_id)
        if not all(x in ids for x in ["L1","E1","R1"]): raise HTTPException(409,"尚未集齐三个关键视角")
        if len(data.answers)!=3 or len({a.question_id for a in data.answers})!=3: raise HTTPException(422,"请回答全部三个问题")
        answer_map={a.question_id:a for a in data.answers}; score=0
        for q in CASE["questions"]:
            a=answer_map.get(q["id"])
            if a and a.option_id==q['answer'] and a.clue_id in ids and (valid_forensic_report(db,m.room_id,a.clue_id) if q['id']=='source' else a.clue_id in q['evidence']): score+=1
        s=Submission(room_id=m.room_id,member_id=m.id,score=score); db.add(s); db.commit()
        return {"id":s.id,"score":score,"can_reveal":score==3}

@app.post("/api/rooms/{code}/reveal/{submission_id}")
def reveal(code: str,submission_id: int, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); room=db.get(Room,m.room_id); sub=db.get(Submission,submission_id)
        if not sub or sub.room_id!=room.id or sub.score!=3: raise HTTPException(403,"需要正确的团队结论")
        room.status="revealed"; db.commit(); return {"revealed":True}

@app.get("/api/rooms/{code}/result")
def result(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization); room=db.get(Room,m.room_id)
        if room.status!="revealed": raise HTTPException(403,"真相尚未揭晓")
        shares=db.scalars(select(Shared).where(Shared.room_id==room.id)).all()
        return {"truth":CASE["truth"],"timeline":CASE["timeline"],"contributions":[{"role":db.get(Member,s.member_id).role,"name":db.get(Member,s.member_id).name,"clue_id":s.clue_id,"title":CLUES[s.clue_id]["title"] if s.clue_id in CLUES else "声学分析报告"} for s in shares]}


@app.post('/api/rooms/{code}/analysis')
def create_analysis(code: str, data: AnalysisInput, authorization: Optional[str]=Header(default=None)):
    from forensics import VERSION
    from stereo_locator import VERSION as LOCATOR_VERSION
    with Session(engine) as db:
        begin_locked(db);m=membership(db,code,authorization)
        if engine.dialect.name!='sqlite': db.execute(select(Room).where(Room.id==m.room_id).with_for_update())
        if not can_read(db,m,'L1'): raise HTTPException(403,'无权分析这段录音')
        raw=stft_source_path(data.audio_id).read_bytes() if data.audio_id else sample_sound(data.sample)
        values={**data.model_dump(exclude={'sample'}),'version':VERSION,'content_sha256':hashlib.sha256(raw).hexdigest()}
        if data.sample!='case': values['sample']=data.sample
        if data.method=='auto': values['locator_version']=LOCATOR_VERSION
        elif data.method=='auto_fusion':
            from stereo_locator_v2_fusion import VERSION as FUSION_VERSION
            values['locator_version']=FUSION_VERSION
        elif data.method=='auto_snr_model':
            from stereo_locator_snr_model import VERSION as MODEL_VERSION
            values['locator_version']=MODEL_VERSION
        elif data.method == 'auto_weak90':
            from weak90_runtime.entry import VERSION as WEAK90_VERSION
            values['locator_version']=WEAK90_VERSION
        elif data.method == 'auto_track_pair':
            from stereo_track_runtime import PAIR_VERSION
            values['locator_version']=PAIR_VERSION
        elif data.method in ('auto_track_group','auto_track_35'):
            from stereo_track_runtime import VERSION as TRACK_VERSION
            values['locator_version']=TRACK_VERSION+('-35' if data.method=='auto_track_35' else '-150')
        params=json.dumps(values,sort_keys=True)
        old=db.scalar(select(AnalysisTask).where(AnalysisTask.room_id==m.room_id,AnalysisTask.member_id==m.id,AnalysisTask.clue_id=='L1',AnalysisTask.params==params,AnalysisTask.status.in_(['pending','running','succeeded'])).order_by(AnalysisTask.id.desc()).with_for_update())
        if old: return task_view(old)
        active=db.scalars(select(AnalysisTask.id).where(AnalysisTask.member_id==m.id,AnalysisTask.status.in_(['pending','running'])).with_for_update()).all()
        if len(active)>=3: raise HTTPException(429,'等待中的任务过多')
        cutoff=(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()
        recent=db.scalars(select(AnalysisTask.id).where(AnalysisTask.member_id==m.id,AnalysisTask.created_at>=cutoff).with_for_update()).all()
        if len(recent)>=12: raise HTTPException(429,'提交过于频繁，请稍后再试')
        t=AnalysisTask(room_id=m.room_id,member_id=m.id,clue_id='L1',task_type='stft',params=params);db.add(t);db.commit();db.refresh(t);return task_view(t)

@app.get('/api/rooms/{code}/speech-evidence/{audio_id}')
def speech_evidence(code: str, audio_id: str, authorization: Optional[str]=Header(default=None)):
    from pathlib import Path
    from fastapi.responses import FileResponse
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if m.role!='listener': raise HTTPException(404,'语音证据不存在')
    path=speech_path(audio_id)
    if not path.is_file(): raise HTTPException(404,'语音证据不存在')
    media_type = 'audio/flac' if path.suffix.lower() == '.flac' else 'audio/wav'
    return FileResponse(path,media_type=media_type,filename=path.name,headers={'Cache-Control':'no-store'})

@app.post('/api/rooms/{code}/analysis/asr')
def create_asr_analysis(code: str, data: ASRInput, authorization: Optional[str]=Header(default=None)):
    speech_path(data.audio_id)
    params=json.dumps({'audio_id':data.audio_id,'model':'tiny','compute_type':'int8'},sort_keys=True)
    with Session(engine) as db:
        begin_locked(db);m=membership(db,code,authorization)
        if m.role!='listener': raise HTTPException(403,'无权分析这段语音证据')
        old=db.scalar(select(AnalysisTask).where(AnalysisTask.room_id==m.room_id,AnalysisTask.member_id==m.id,AnalysisTask.task_type=='asr',AnalysisTask.params==params,AnalysisTask.status.in_(['pending','running','succeeded'])).order_by(AnalysisTask.id.desc()).with_for_update())
        if old:return task_view(old)
        active=db.scalars(select(AnalysisTask.id).where(AnalysisTask.member_id==m.id,AnalysisTask.status.in_(['pending','running'])).with_for_update()).all()
        if len(active)>=3:raise HTTPException(429,'等待中的任务过多')
        t=AnalysisTask(room_id=m.room_id,member_id=m.id,clue_id='S1',task_type='asr',params=params);db.add(t);db.commit();db.refresh(t);return task_view(t)

@app.get('/api/rooms/{code}/analysis')
def list_analysis(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        return [task_view(t) for t in db.scalars(select(AnalysisTask).where(AnalysisTask.room_id==m.room_id,or_(AnalysisTask.member_id==m.id,AnalysisTask.public==1)).order_by(AnalysisTask.id.desc())).all()]

@app.get('/api/rooms/{code}/analysis-updates')
def analysis_updates(code: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        rows=db.execute(select(AnalysisTask.id,AnalysisTask.status).where(
            AnalysisTask.room_id==m.room_id,AnalysisTask.member_id==m.id).order_by(AnalysisTask.id.desc()).limit(100)).all()
        return [{'id':r.id,'status':r.status} for r in rows]

@app.get('/api/rooms/{code}/analysis/{task_id}')
def get_analysis(code: str, task_id: int, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization);return task_view(accessible_task(db,m,task_id))

@app.get('/api/rooms/{code}/analysis/{task_id}/audio')
def analysis_audio(code: str, task_id: int, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization);t=accessible_task(db,m,task_id)
        if not t.audio: raise HTTPException(404,'音频尚未生成')
        return Response(t.audio,media_type='audio/wav',headers={'Cache-Control':'no-store'})

@app.put('/api/rooms/{code}/analysis/{task_id}/note')
def analysis_note(code: str, task_id: int, data: TextInput, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization);t=accessible_task(db,m,task_id,True)
        if t.status!='succeeded': raise HTTPException(409,'结果尚未完成')
        if t.public: raise HTTPException(409,'公开后的报告不可修改')
        t.note=data.body;db.commit();return task_view(t)

@app.post('/api/rooms/{code}/analysis/{task_id}/publish')
def publish_analysis(code: str, task_id: int, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        begin_locked(db);m=membership(db,code,authorization)
        if engine.dialect.name!='sqlite': db.execute(select(Room).where(Room.id==m.room_id).with_for_update())
        t=accessible_task(db,m,task_id,True)
        if t.status!='succeeded': raise HTTPException(409,'结果尚未完成')
        if json.loads(t.params).get('sample','case')!='case': raise HTTPException(409,'演示样本不能公开为案件证据')
        t.public=1
        report_id=('A' if t.task_type=='asr' else 'F')+str(t.id)
        existing=db.scalar(select(Shared).where(Shared.room_id==m.room_id,Shared.clue_id==report_id).with_for_update())
        if not existing:
            n=db.scalar(select(func.count(Shared.id)).where(Shared.room_id==m.room_id))
            db.add(Shared(room_id=m.room_id,clue_id=report_id,member_id=m.id,x=45+(n%3)*225,y=40+(n//3)*210))
        db.commit();return task_view(t)

@app.post('/api/rooms/{code}/analysis/{task_id}/retry')
def retry_analysis(code: str, task_id: int, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization);t=accessible_task(db,m,task_id,True)
        if t.status!='failed' or t.attempts>=3: raise HTTPException(409,'不能重试此任务')
        t.status='pending';t.error=None;db.commit();return task_view(t)
