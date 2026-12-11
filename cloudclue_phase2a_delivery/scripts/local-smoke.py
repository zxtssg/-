"""Small isolated SQLite checks for Phase2A schema, metrics and corpus gate."""
import os
import sys

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ENABLE_PHASE2A_EVIDENCE"] = "1"
sys.path.insert(0, "backend")

import main
from migrate import migrate
from phase2a_metrics import game_metric_lines
from sqlalchemy.orm import Session

migrate()
with Session(main.engine) as db:
    room = main.Room(code="P2ASMOKE")
    db.add(room)
    db.flush()
    db.add(main.Member(room_id=room.id, name="smoke", token_hash=main.digest("test"), role="listener"))
    db.commit()
    lines = game_metric_lines(db, main.Room, main.Member, main.Shared, main.Submission, main.AnalysisTask)
    assert "game_active_rooms 1" in lines
    assert "game_active_players 1" in lines
    assert 'game_active_players_by_role{role="listener"} 1' in lines
assert main.speech_path("speech-05s-v1").is_file()
assert main.event_kind("POST", "/api/rooms/ABC/analysis/asr") == "asr_submitted"
assert main.event_kind("GET", "/api/rooms/ABC/clues/L1") == "evidence_access"
print("phase2a_local_smoke=passed schema_v3_metrics_corpus_gate_route_classification")
