import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from test_game import create, join, role, post, get, close_database, remove_database_files
import main
import forensics
from ai_services import asr_worker


class FakeASRService:
    model_version = "test-double"

    def transcribe(self, audio_path: Path):
        assert audio_path.is_file()
        return {
            "transcription": "test-only actual worker dispatch",
            "segments": [{"start": 0.0, "end": 1.0, "text": "test-only actual worker dispatch"}],
            "audio_duration": 1.0,
            "model_version": self.model_version,
            "execution_time": 0.001,
        }


def test_asr_worker_claim_isolated_from_stft_and_report_is_shared():
    code, token = create()
    role(code, token, "listener")
    staff = join(code, "员工")
    role(code, staff, "staff")
    assert get(f"/rooms/{code}/speech-evidence/night-shift-en", staff).status_code == 404
    assert post(f"/rooms/{code}/analysis/asr", {"audio_id": "night-shift-en"}, staff).status_code == 403
    assert get(f"/rooms/{code}/speech-evidence/night-shift-en", token).status_code == 200
    created = post(f"/rooms/{code}/analysis/asr", {"audio_id": "night-shift-en"}, token)
    assert created.status_code == 200
    task = created.json()
    assert task["task_type"] == "asr" and task["status"] == "pending"
    assert post(f"/rooms/{code}/analysis/asr", {"audio_id": "night-shift-en"}, token).json()["id"] == task["id"]

    assert not forensics.run_once()
    assert asr_worker.run_once(FakeASRService())
    result = get(f"/rooms/{code}/analysis/{task['id']}", token).json()
    assert result["status"] == "succeeded"
    assert result["transcription"] == "test-only actual worker dispatch"
    assert result["segments"][0]["start"] == 0.0
    assert get(f"/rooms/{code}/analysis/{task['id']}", staff).status_code == 404

    assert post(f"/rooms/{code}/analysis/{task['id']}/publish", {}, token).status_code == 200
    board = get(f"/rooms/{code}/board", token).json()
    card = next(c for c in board["cards"] if c["id"] == f"A{task['id']}")
    assert "test-only actual worker dispatch" in card["content"]
    shared = get(f"/rooms/{code}/analysis/{task['id']}", staff)
    assert shared.status_code == 200 and shared.json()["public"]
    shared_board = get(f"/rooms/{code}/board", staff).json()
    assert any(c["id"] == f"A{task['id']}" for c in shared_board["cards"])
    with Session(main.engine) as db:
        stored = db.get(main.AnalysisTask, task["id"])
        assert stored.task_type == "asr"
        assert json.loads(stored.result)["model_version"] == "test-double"


def test_existing_analysis_rows_default_to_stft():
    code, token = create()
    role(code, token, "listener")
    created = post(f"/rooms/{code}/analysis", {"start": 4, "end": 6, "method": "right"}, token)
    assert created.status_code == 200
    assert created.json()["task_type"] == "stft"


def test_migration_adds_task_type_to_existing_rows_idempotently():
    from migrate import migrate

    code, token = create()
    role(code, token, "listener")
    created = post(f"/rooms/{code}/analysis", {"start": 4, "end": 6, "method": "right"}, token)
    assert created.status_code == 200
    task_id = created.json()["id"]
    with main.engine.begin() as conn:
        conn.exec_driver_sql("DROP INDEX IF EXISTS ix_analysis_tasks_task_type")
        conn.exec_driver_sql("ALTER TABLE analysis_tasks DROP COLUMN task_type")
    migrate()
    migrate()
    with Session(main.engine) as db:
        restored = db.get(main.AnalysisTask, task_id)
        assert restored.task_type == "stft"


def test_asr_lease_renews_while_a_task_is_running(monkeypatch):
    code, token = create()
    role(code, token, "listener")
    task = post(f"/rooms/{code}/analysis/asr", {"audio_id": "night-shift-en"}, token).json()
    initial_lease = "2000-01-01T00:00:00+00:00"
    with Session(main.engine) as db:
        row = db.get(main.AnalysisTask, task["id"])
        row.status = "running"
        row.worker = "lease-renewal-test"
        row.lease_until = initial_lease
        db.commit()

    monkeypatch.setattr(asr_worker, "LEASE_SECONDS", 60)
    monkeypatch.setattr(asr_worker, "LEASE_RENEW_INTERVAL_SECONDS", 0.01)
    stop = threading.Event()
    thread = threading.Thread(
        target=asr_worker._renew_lease,
        args=(stop, task["id"], "lease-renewal-test", main.engine),
    )
    thread.start()
    time.sleep(0.05)
    stop.set()
    thread.join(timeout=1)

    with Session(main.engine) as db:
        row = db.get(main.AnalysisTask, task["id"])
        renewed = datetime.fromisoformat(row.lease_until)
        assert row.status == "running"
        assert renewed > datetime.now(timezone.utc)
        assert row.worker == "lease-renewal-test"
