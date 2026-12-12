import os
import sys
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
TEST_DIR=tempfile.TemporaryDirectory(prefix="other-clue-test-")
os.environ["DATABASE_URL"]="sqlite:///"+(Path(TEST_DIR.name)/"test.sqlite3").as_posix()
from fastapi.testclient import TestClient
import pytest
import main

client=TestClient(main.app)
@pytest.fixture(scope='session', autouse=True)
def remove_database_files():
    yield
    client.close()
    main.engine.dispose()
    TEST_DIR.cleanup()

@pytest.fixture(autouse=True)
def close_database():
    yield
    main.engine.dispose()
    # Tests share one temporary database path, but each case starts with a clean
    # schema/data set so pending rows cannot leak into a later Worker test.
    main.Base.metadata.drop_all(main.engine)
    main.Base.metadata.create_all(main.engine)

def post(path,data,token=None):
    return client.post("/api"+path,json=data,headers={"Authorization":"Bearer "+token} if token else {})
def get(path,token=None):
    return client.get("/api"+path,headers={"Authorization":"Bearer "+token} if token else {})
def put(path,data,token):
    return client.put("/api"+path,json=data,headers={"Authorization":"Bearer "+token})
def create():
    r=post("/rooms",{"name":"听众甲"});assert r.status_code==200,r.text
    d=r.json();return d["code"],d["token"]
def join(code,name):
    r=post("/rooms/join",{"name":name,"code":code});assert r.status_code==200,r.text
    return r.json()["token"]
def role(code,token,name):
    return post(f"/rooms/{code}/role",{"role":name},token)
def share(code,token,id):
    return post(f"/rooms/{code}/share",{"clue_id":id},token)

def test_complete_case_permissions_and_persistence():
    code,a=create();b=join(code,"员工乙");c=join(code,"记者丙")
    assert post("/rooms/join",{"name":"第四人","code":code}).status_code==409
    assert role(code,a,"listener").status_code==200
    assert role(code,b,"listener").status_code==409
    assert role(code,b,"staff").status_code==200
    assert role(code,c,"reporter").status_code==200
    assert role(code,a,"reporter").status_code==409
    for token,prefix in [(a,"L"),(b,"E"),(c,"R")]:
        data=get(f"/rooms/{code}/clues",token).json()
        assert len(data)==3 and all(x["id"].startswith(prefix) for x in data)
    assert get(f"/rooms/{code}/clues/E2",a).status_code==404
    assert get(f"/rooms/{code}/clues/E3/image",a).status_code==404
    assert b"<svg" in get(f"/rooms/{code}/clues/E3/image",b).content
    assert get(f"/rooms/{code}/clues/L1/audio",b).status_code==404
    audio=get(f"/rooms/{code}/clues/L1/audio",a)
    assert audio.status_code==200 and audio.content[:4]==b"RIFF"
    assert get(f"/rooms/{code}/result",a).status_code==403
    assert share(code,a,"E2").status_code==403
    assert put(f"/rooms/{code}/notes",{"body":"只给自己看的笔记"},a).status_code==200
    assert get(f"/rooms/{code}/notes",b).json()["body"]==""
    for token,id in [(a,"L1"),(b,"E1"),(b,"E2"),(c,"R1"),(c,"R3")]:
        assert share(code,token,id).status_code==200
    assert get(f"/rooms/{code}/clues/E2",a).status_code==200
    assert get(f"/rooms/{code}/clues/L1/audio",b).status_code==200
    assert share(code,a,"L1").status_code==200
    assert post(f"/rooms/{code}/messages",{"body":"这两条记录互相矛盾"},a).status_code==200
    link=post(f"/rooms/{code}/links",{"a":"L1","b":"E1","relation":"contradict","reason":"时间对不上"},b)
    assert link.status_code==200,link.text
    linkid=link.json()["id"]
    assert post(f"/rooms/{code}/links",{"a":"E1","b":"L1","relation":"support"},b).status_code==409
    assert put(f"/rooms/{code}/board/L1/position",{"x":242,"y":181},a).status_code==200
    main.engine.dispose()
    board=get(f"/rooms/{code}/board",c).json()
    assert len(board["cards"])==5 and len(board["links"])==1
    assert board["messages"][0]["body"]=="这两条记录互相矛盾"
    assert next(x for x in board["cards"] if x["id"]=="L1")["x"]==242
    assert get(f"/rooms/{code}/notes",a).json()["body"]=="只给自己看的笔记"
    assert get(f"/rooms/{code}/questions",a).json()["unlocked"]
    # Correct answers without a computed report cannot obtain full credit.
    no_report=[{"question_id":"source","option_id":"digital","clue_id":"R1"},{"question_id":"cause","option_id":"scheduled","clue_id":"E2"},{"question_id":"departure","option_id":"protect","clue_id":"R3"}]
    assert post(f"/rooms/{code}/submissions",{"answers":no_report},a).json()['score']==2
    import forensics
    task=post(f"/rooms/{code}/analysis",{"start":4,"end":6,"method":"right"},a).json()
    assert forensics.run_once()
    assert post(f"/rooms/{code}/analysis/{task['id']}/publish",{},a).status_code==200
    answers=[{"question_id":"source","option_id":"digital","clue_id":"F"+str(task['id'])},{"question_id":"cause","option_id":"scheduled","clue_id":"E2"},{"question_id":"departure","option_id":"protect","clue_id":"R3"}]
    wrong=[dict(x) for x in answers];wrong[0]["option_id"]="tape"
    sub=post(f"/rooms/{code}/submissions",{"answers":wrong},a).json()
    assert sub["score"]==2 and not sub["can_reveal"]
    assert post(f"/rooms/{code}/reveal/{sub['id']}",{},a).status_code==403
    sub=post(f"/rooms/{code}/submissions",{"answers":answers},a).json()
    assert sub["score"]==3 and sub["can_reveal"]
    assert post(f"/rooms/{code}/reveal/{sub['id']}",{},b).status_code==200
    main.engine.dispose()
    final=get(f"/rooms/{code}/result",c)
    assert final.status_code==200 and "数字" in final.json()["truth"]
    assert len(final.json()["contributions"])==6
    assert client.delete(f"/api/rooms/{code}/links/{linkid}",headers={"Authorization":"Bearer "+a}).status_code==200
    assert get(f"/rooms/{code}/board",c).json()["links"]==[]

def test_race_for_same_role():
    code,a=create();b=join(code,"另一位")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda t:role(code,t,"listener").status_code,[a,b]))
    assert sorted(results)==[200,409], results

def test_no_cross_room_or_answer_leak():
    code,a=create();other,b=create()
    role(code,a,"listener");role(other,b,"reporter")
    assert get(f"/rooms/{code}",b).status_code==403
    assert get(f"/rooms/{code}/result",b).status_code==403
    q=get(f"/rooms/{code}/questions",a).json()
    assert not q["unlocked"] and "answer" not in str(q) and "truth" not in str(q)
    assert post(f"/rooms/{code}/submissions",{"answers":[]},a).status_code==409

