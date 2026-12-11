"""Pilot queued ASR workloads with one and two workers in isolated SQLite DBs."""
from __future__ import annotations

import csv
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
CORPUS = ROOT / "experiments" / "phase1a_audio"
SPEECH_DIR = BACKEND / "case_data" / "speech"
DELIVERY = ROOT / "cloudclue_phase1a_delivery"


def trial(worker_count: int, job_count: int, db_file: str, report_file: str) -> None:
    os.environ["DATABASE_URL"] = "sqlite:///" + Path(db_file).as_posix()
    os.environ["AUTO_CREATE_SCHEMA"] = "1"
    sys.path.insert(0, str(BACKEND))
    from main import AnalysisTask, Base, Member, Room, engine, now
    from sqlalchemy.orm import Session

    Base.metadata.create_all(engine)
    instance_threads = 2 if worker_count == 1 else 1  # equal total thread budget
    stop_file = Path(db_file).with_suffix(".stop")
    env = os.environ.copy()
    env.update({"ASR_WORKER_STOP_FILE": str(stop_file), "WHISPER_CPU_THREADS": str(instance_threads),
        "WHISPER_CACHE_DIR": str(ROOT / "model-cache" / "huggingface"), "AUTO_CREATE_SCHEMA": "0"})
    heartbeat_files = [Path(db_file).with_suffix(f".worker{i}.heartbeat") for i in range(worker_count)]
    processes = []
    rows = []
    process_stats: dict[int, dict[str, float]] = {}
    try:
        cold_start_begin = time.perf_counter()
        for i, heartbeat in enumerate(heartbeat_files):
            worker_env = {**env, "ASR_WORKER_HEARTBEAT": str(heartbeat)}
            p = subprocess.Popen([sys.executable, "-m", "ai_services.asr_worker"], cwd=BACKEND,
                env=worker_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            processes.append(p)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and not all(x.exists() for x in heartbeat_files):
            if any(p.poll() is not None for p in processes):
                raise RuntimeError("ASR worker exited during model startup")
            time.sleep(0.05)
        if not all(x.exists() for x in heartbeat_files):
            raise TimeoutError("ASR worker model startup exceeded 120 seconds")
        startup = time.perf_counter() - cold_start_begin
        for p in processes:
            child = psutil.Process(p.pid)
            process_stats[p.pid] = {"cpu_start": child.cpu_times().user + child.cpu_times().system,
                "rss_peak": child.memory_info().rss}

        sample_ids = [f"speech-{d:02d}s-v{v}" for d in (5, 10, 20, 30, 60) for v in (1, 2, 3, 4)][:job_count]
        room = Room(code=f"P{worker_count}{job_count:02d}")
        with Session(engine) as db:
            db.add(room); db.flush()
            member = Member(room_id=room.id, name="pilot", role="listener", token_hash=f"pilot-{worker_count}-{job_count}")
            db.add(member); db.flush()
            created = now()
            tasks = []
            for audio_id in sample_ids:
                task = AnalysisTask(room_id=room.id, member_id=member.id, clue_id="S1", task_type="asr",
                    params=json.dumps({"audio_id": audio_id, "model": "tiny", "compute_type": "int8"}, sort_keys=True),
                    status="pending", created_at=created)
                db.add(task); tasks.append(task)
            db.commit()
            task_ids = [t.id for t in tasks]
        began = time.perf_counter()
        states = {}
        while time.monotonic() - began < 300:
            for p in processes:
                if p.poll() is not None:
                    raise RuntimeError(f"worker process {p.pid} exited unexpectedly")
                child = psutil.Process(p.pid)
                stat = process_stats[p.pid]
                stat["rss_peak"] = max(stat["rss_peak"], child.memory_info().rss)
                cpu = child.cpu_times()
                stat["cpu_end"] = cpu.user + cpu.system
            with Session(engine) as db:
                current = db.query(AnalysisTask).filter(AnalysisTask.id.in_(task_ids)).all()
                states = {t.id: t for t in current}
                if len(states) == job_count and all(t.status in ("succeeded", "failed") for t in current):
                    break
            time.sleep(0.05)
        finished = time.perf_counter()
        if len(states) != job_count:
            raise TimeoutError(f"tasks incomplete: {len(states)}/{job_count}")
        succeeded = [t for t in states.values() if t.status == "succeeded"]
        failed = [t for t in states.values() if t.status != "succeeded"]
        queue = sorted((datetime.fromisoformat(t.started_at) - datetime.fromisoformat(t.created_at)).total_seconds()
            for t in succeeded if t.started_at)
        worker_ids = sorted({t.worker for t in succeeded if t.worker})
        # Windows sandbox process counters for child PIDs were implausibly small
        # (about 4 MiB) and CPU time stayed at zero after real model inference.
        # Do not publish those values as resource measurements.
        rows.append({"worker_count": worker_count, "cpu_threads_per_worker": instance_threads,
            "total_cpu_thread_budget": worker_count * instance_threads, "submitted": job_count,
            "executed": len(succeeded) + len(failed), "succeeded": len(succeeded), "failed": len(failed),
            "result_reuse": 0, "completion_rate": len(succeeded) / job_count,
            "worker_startup_to_ready_seconds": startup, "time_to_all_terminal_seconds": finished - began,
            "throughput_tasks_per_second": len(succeeded) / (finished - began),
            "queue_wait_p50_seconds": (queue[(len(queue)-1)//2] + queue[len(queue)//2]) / 2 if queue else "",
            "queue_wait_p95_seconds": queue[min(len(queue)-1, math.ceil(len(queue)*0.95)-1)] if queue else "",
            "queue_length_peak": job_count, "aggregate_worker_cpu_seconds": "",
            "aggregate_peak_rss_mb_sampled": "",
            "configured_workers_that_processed_tasks": worker_count if worker_ids else 0,
            "duplicate_or_retry_claims": sum(t.attempts for t in states.values()) - len(states),
            "task_execution_seconds_mean": sum(t.duration_seconds or 0 for t in succeeded) / max(1, len(succeeded)),
            "notes": "Fresh pending DB rows; different registered audio IDs; no API dedupe/cache; equal 2-thread total budget. Worker-child CPU/RSS counters were implausible under this Windows sandbox (0 CPU seconds/about 4 MiB), so resource fields are blank.",
        })
    finally:
        stop_file.touch()
        for p in processes:
            try: p.wait(timeout=15)
            except subprocess.TimeoutExpired: p.terminate(); p.wait(timeout=8)
        engine.dispose()
        stop_file.unlink(missing_ok=True)
        for path in heartbeat_files:
            path.unlink(missing_ok=True)
    Path(report_file).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--trial":
        trial(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5])
        return
    copied = []
    try:
        for audio in CORPUS.glob("speech-*.wav"):
            target = SPEECH_DIR / audio.name
            if target.exists():
                raise FileExistsError(f"Refusing to overwrite existing evidence file: {target}")
            shutil.copy2(audio, target)
            copied.append(target)
        rows = []
        for workers in (1, 2):
            for count in (1, 5, 10, 20):
                with tempfile.TemporaryDirectory(prefix="phase1a-pilot-") as temp:
                    db_file = str(Path(temp) / "pilot.sqlite3")
                    result_file = str(Path(temp) / "result.json")
                    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--trial",
                        str(workers), str(count), db_file, result_file], cwd=BACKEND, check=True,
                        env={**os.environ, "WHISPER_CACHE_DIR": str(ROOT / "model-cache" / "huggingface")})
                    rows.extend(json.loads(Path(result_file).read_text(encoding="utf-8")))
        out = DELIVERY / "worker_concurrency_results.csv"
        DELIVERY.mkdir(exist_ok=True, parents=True)
        with out.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
        (DELIVERY / "logs" / "worker_pilot.json").write_text(json.dumps({
            "environment": "local Windows; temporary isolated SQLite database per trial; real faster-whisper workers",
            "runs": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"runs": len(rows), "csv": str(out)}, indent=2))
    finally:
        for path in copied:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
