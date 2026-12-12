from __future__ import annotations

import json
import logging
import os
import socket
import time
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from ai_services.asr import ASRService

LEASE_SECONDS = max(30, int(os.getenv("ASR_LEASE_SECONDS", "120")))
LEASE_RENEW_INTERVAL_SECONDS = max(
    5,
    min(
        int(os.getenv("ASR_LEASE_RENEW_INTERVAL_SECONDS", "30")),
        LEASE_SECONDS // 2,
    ),
)
EVIDENCE_DIR = Path(__file__).resolve().parents[1] / "case_data" / "speech"
logger = logging.getLogger(__name__)
_FIRST_TASK = True


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _renew_lease(stop: threading.Event, task_id: int, owner: str, engine: object) -> None:
    """Extend an active ASR claim while inference is running."""
    from sqlalchemy import update
    from sqlalchemy.orm import Session

    from main import AnalysisTask

    while not stop.wait(LEASE_RENEW_INTERVAL_SECONDS):
        lease = (datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS)).isoformat()
        try:
            with Session(engine) as db:
                changed = db.execute(
                    update(AnalysisTask)
                    .where(
                        AnalysisTask.id == task_id,
                        AnalysisTask.task_type == "asr",
                        AnalysisTask.status == "running",
                        AnalysisTask.worker == owner,
                    )
                    .values(lease_until=lease)
                )
                db.commit()
                if changed.rowcount != 1:
                    logger.warning("ASR lease ownership lost for task %s", task_id)
                    return
        except Exception:
            logger.exception("ASR lease renewal failed for task %s", task_id)


def run_once(service: ASRService) -> bool:
    global _FIRST_TASK
    from main import AnalysisTask, engine, speech_path
    from phase2a_telemetry import task_clock, task_cost, wav_features, worker_config

    now = stamp()
    lease = (datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS)).isoformat()
    with Session(engine) as db:
        candidate = db.scalar(
            select(AnalysisTask.id)
            .where(
                AnalysisTask.task_type == "asr",
                or_(
                    AnalysisTask.status == "pending",
                    (AnalysisTask.status == "running") & (AnalysisTask.lease_until < now),
                ),
            )
            .order_by(AnalysisTask.id)
            .limit(1)
        )
        if candidate is None:
            return False
        owner = socket.gethostname() + "-asr-" + secrets.token_hex(8)
        changed = db.execute(
            update(AnalysisTask)
            .where(
                AnalysisTask.id == candidate,
                AnalysisTask.task_type == "asr",
                or_(
                    AnalysisTask.status == "pending",
                    (AnalysisTask.status == "running") & (AnalysisTask.lease_until < now),
                ),
            )
            .values(
                status="running",
                worker=owner,
                started_at=now,
                lease_until=lease,
                attempts=AnalysisTask.attempts + 1,
            )
        )
        db.commit()
        if changed.rowcount != 1:
            return True
        task = db.get(AnalysisTask, candidate)
        if task.attempts > 3:
            task.status = "failed"
            task.error = "ASR 任务租约多次过期"
            task.finished_at = stamp()
            task.lease_until = None
            db.commit()
            return True
        params = json.loads(task.params)

    started = task_clock()
    cold_start = _FIRST_TASK
    _FIRST_TASK = False
    renew_stop = threading.Event()
    renew_thread = threading.Thread(
        target=_renew_lease,
        args=(renew_stop, candidate, owner, engine),
        name=f"asr-lease-{candidate}",
        daemon=True,
    )
    renew_thread.start()
    # Phase 2B uses a dedicated, serial ASR Pod. Sample its container memory
    # during each task; this is the observed container peak, including model
    # residency, rather than an incremental allocation attributed to audio.
    memory_stop = threading.Event()
    memory_observed: dict[str, int | None] = {"peak": None}
    memory_thread = None
    if os.getenv("PHASE2B_TASK_MEMORY_SAMPLING") == "1":
        def sample_memory() -> None:
            for path in (Path("/sys/fs/cgroup/memory.current"),
                         Path("/sys/fs/cgroup/memory/memory.usage_in_bytes")):
                if path.is_file():
                    break
            else:
                return
            while not memory_stop.is_set():
                try:
                    value = int(path.read_text())
                    memory_observed["peak"] = max(memory_observed["peak"] or 0, value)
                except (OSError, ValueError):
                    pass
                memory_stop.wait(0.02)
        memory_thread = threading.Thread(target=sample_memory, name="asr-task-memory", daemon=True)
        memory_thread.start()
    try:
        audio_id = params["audio_id"]
        if not audio_id.replace("-", "").isalnum():
            raise ValueError("无效的语音证据编号")
        audio_path = speech_path(audio_id).resolve()
        if not audio_path.is_file():
            raise FileNotFoundError("语音证据文件不存在")
        result = service.transcribe(audio_path)
        result["telemetry"] = {
            **task_cost(started), **wav_features(audio_path), **worker_config(),
            "beam_size": 1, "cold_start": cold_start,
            "cpu_attribution": "serial_worker_process_time_delta",
        }
        error = None
    except Exception as exc:
        result = None
        error = str(exc)[:500]
    finally:
        memory_stop.set()
        if memory_thread is not None:
            memory_thread.join(timeout=1)
        if result is not None and "telemetry" in result:
            result["telemetry"]["task_container_memory_peak_bytes"] = memory_observed["peak"]
            result["telemetry"]["memory_attribution"] = "serial_pod_container_current_sampled_20ms"
        renew_stop.set()
        renew_thread.join(timeout=LEASE_RENEW_INTERVAL_SECONDS + 1)

    values = {
        "duration_seconds": time.perf_counter() - started[0],
        "finished_at": stamp(),
        "lease_until": None,
        "status": "failed" if error else "succeeded",
        "error": error,
    }
    if result is not None:
        values["result"] = json.dumps(result, ensure_ascii=False)
    with Session(engine) as db:
        db.execute(
            update(AnalysisTask)
            .where(
                AnalysisTask.id == candidate,
                AnalysisTask.task_type == "asr",
                AnalysisTask.status == "running",
                AnalysisTask.worker == owner,
            )
            .values(**values)
        )
        db.commit()
    return True


def main() -> None:
    import signal
    from phase2a_telemetry import serve_metrics

    from pathlib import Path

    service = ASRService.load()
    serve_metrics()
    heartbeat = os.getenv("ASR_WORKER_HEARTBEAT", str(Path.cwd() / "asr-worker.heartbeat"))
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    from main import engine
    heartbeat_stop = threading.Event()

    def write_heartbeat() -> None:
        while not heartbeat_stop.is_set():
            try:
                Path(heartbeat).write_text(stamp(), encoding="utf-8")
            except OSError:
                logger.exception("Could not update ASR worker readiness heartbeat")
            heartbeat_stop.wait(10)

    heartbeat_thread = threading.Thread(
        target=write_heartbeat,
        name="asr-readiness-heartbeat",
        daemon=True,
    )
    heartbeat_thread.start()
    try:
        stop_file = os.getenv("ASR_WORKER_STOP_FILE")
        while not stopping and not (stop_file and Path(stop_file).exists()):
            if not run_once(service):
                time.sleep(1)
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=11)
        engine.dispose()


if __name__ == "__main__":
    main()
