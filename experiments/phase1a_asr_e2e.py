"""Exercise real ASR task submission, worker execution, result and report sharing."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def main() -> None:
    temp = tempfile.TemporaryDirectory(prefix="phase1a-asr-")
    os.environ["DATABASE_URL"] = "sqlite:///" + (Path(temp.name) / "asr.sqlite3").as_posix()
    os.environ["AUTO_CREATE_SCHEMA"] = "1"
    os.environ["WHISPER_CACHE_DIR"] = str(ROOT / "model-cache" / "huggingface")
    os.environ["HF_HUB_OFFLINE"] = "1"
    import sys
    sys.path.insert(0, str(BACKEND))
    import main as api
    from ai_services.asr import ASRService
    from ai_services import asr_worker

    client = TestClient(api.app)
    try:
        created = client.post("/api/rooms", json={"name": "语音验证"})
        created.raise_for_status()
        room = created.json()
        headers = {"Authorization": "Bearer " + room["token"]}
        code = room["code"]
        client.post(f"/api/rooms/{code}/role", json={"role": "listener"}, headers=headers).raise_for_status()
        audio = client.get(f"/api/rooms/{code}/speech-evidence/night-shift-en", headers=headers)
        audio.raise_for_status()
        submitted = client.post(f"/api/rooms/{code}/analysis/asr", json={"audio_id": "night-shift-en"}, headers=headers)
        submitted.raise_for_status()
        task = submitted.json()
        deduped = client.post(f"/api/rooms/{code}/analysis/asr", json={"audio_id": "night-shift-en"}, headers=headers)
        deduped.raise_for_status()
        service = ASRService.load()
        worker_started = time.perf_counter()
        claimed = asr_worker.run_once(service)
        worker_elapsed = time.perf_counter() - worker_started
        if not claimed:
            raise RuntimeError("ASR worker did not claim the submitted task")
        result_response = client.get(f"/api/rooms/{code}/analysis/{task['id']}", headers=headers)
        result_response.raise_for_status()
        result = result_response.json()
        if result["status"] != "succeeded" or not result["transcription"] or not result["segments"]:
            raise RuntimeError(f"ASR task did not produce transcript/segments: {result.get('error')}")
        published = client.post(f"/api/rooms/{code}/analysis/{task['id']}/publish", json={}, headers=headers)
        published.raise_for_status()
        board = client.get(f"/api/rooms/{code}/board", headers=headers)
        board.raise_for_status()
        card = next(c for c in board.json()["cards"] if c["id"] == f"A{task['id']}")
        report = {
            "status": result["status"], "task_type": result["task_type"],
            "task_id": task["id"], "dedupe_same_task": deduped.json()["id"] == task["id"],
            "audio_http_status": audio.status_code, "audio_bytes": len(audio.content),
            "model_version": result["model_version"], "audio_duration_seconds": result["audio_duration"],
            "queue_wait_seconds": result["queue_wait_time"], "worker_execution_seconds": result["duration_seconds"],
            "worker_wall_seconds_including_claim_and_persistence": worker_elapsed,
            "transcript": result["transcription"], "segments": result["segments"],
            "publish_status": published.status_code, "board_card_id": card["id"],
            "board_contains_transcript": result["transcription"] in card["content"],
            "model_load_seconds": service.loading_seconds,
            "environment": "local Windows, isolated temporary SQLite, one API process via TestClient and one direct ASR worker claim",
        }
        out = ROOT / "cloudclue_phase1a_delivery" / "logs" / "asr_e2e.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in report.items() if k not in ("transcript", "segments")}, ensure_ascii=False, indent=2))
    finally:
        client.close()
        api.engine.dispose()
        temp.cleanup()


if __name__ == "__main__":
    main()
