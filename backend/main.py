from __future__ import annotations
import hashlib, io, json, math, os, secrets, wave, struct
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from typing import Optional
from fastapi import FastAPI, HTTPException, Header, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, String, Integer, Float, Text, ForeignKey, UniqueConstraint, select, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session

ROOT = Path(__file__).resolve().parent
CASE = json.loads((ROOT / "case_data" / "broadcast.json").read_text(encoding="utf-8"))
CLUES = {c["id"]: c for c in CASE["clues"]}
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///" + (ROOT / "investigation.sqlite3").as_posix())
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 30} if DATABASE_URL.startswith("sqlite") else {}, pool_pre_ping=True)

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

Base.metadata.create_all(engine)
app = FastAPI(title="另一份线索 API", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173","http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])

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

@app.get("/api/health")
def health(): return {"ok":True}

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
        if engine.dialect.name != "sqlite": db.execute(select(Room).where(Room.id==room.id).with_for_update())
        if room.status=="revealed": raise HTTPException(409,"案件已经揭晓")
        count=db.scalar(select(func.count(Member.id)).where(Member.room_id==room.id))
        if count>=3: raise HTTPException(409,"房间已满")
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
        if engine.dialect.name != "sqlite": db.execute(select(Room).where(Room.id==m.room_id).with_for_update())
        if m.role:
            if m.role==data.role: return {"role":m.role}
            raise HTTPException(409,"身份已锁定")
        if db.scalar(select(Member).where(Member.room_id==m.room_id,Member.role==data.role)): raise HTTPException(409,"该身份已被选择")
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
    return out.getvalue()

@app.get("/api/rooms/{code}/clues/{clue_id}/audio")
def audio(code: str, clue_id: str, authorization: Optional[str]=Header(default=None)):
    with Session(engine) as db:
        m=membership(db,code,authorization)
        if clue_id!="L1" or not can_read(db,m,clue_id): raise HTTPException(404,"录音不存在")
    return Response(sound(), media_type="audio/wav",headers={"Cache-Control":"no-store"})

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
        old=db.scalar(select(Shared).where(Shared.room_id==m.room_id,Shared.clue_id==data.clue_id))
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
            cards.append({**clue_view(CLUES[s.clue_id]),"x":s.x,"y":s.y,"shared_by":owner.name,"shared_role":owner.role,"shared_at":s.created_at})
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
        old=db.scalar(select(Link).where(Link.room_id==m.room_id,Link.a==a,Link.b==b))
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
            if a and a.option_id==q["answer"] and a.clue_id in q["evidence"] and a.clue_id in ids: score+=1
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
        return {"truth":CASE["truth"],"timeline":CASE["timeline"],"contributions":[{"role":db.get(Member,s.member_id).role,"name":db.get(Member,s.member_id).name,"clue_id":s.clue_id,"title":CLUES[s.clue_id]["title"]} for s in shares]}

