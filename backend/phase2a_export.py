"""Export completed real task records from the deployed API container's DB connection.

Run by kubectl exec; emits JSONL without database credentials or player tokens.
"""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from main import AnalysisTask, Room, engine, speech_path, sound


def delta(later, earlier):
    if not later or not earlier: return None
    return max(0.0, (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", required=True)
    parser.add_argument("--until", required=True)
    args = parser.parse_args()
    with Session(engine) as db:
        rows = db.execute(select(AnalysisTask, Room.code).join(Room, Room.id == AnalysisTask.room_id)
            .where(AnalysisTask.created_at >= args.since, AnalysisTask.created_at <= args.until)
            .order_by(AnalysisTask.id)).all()
        for task, room_code in rows:
            params = json.loads(task.params)
            result = json.loads(task.result) if task.result else {}
            telemetry = result.get("telemetry", {})
            if task.task_type == "asr":
                audio_id = params.get("audio_id")
                input_path = speech_path(audio_id)
                input_bytes = input_path.stat().st_size
            else:
                audio_id = None
                input_bytes = len(sound())
            record = {
                "task_id": task.id, "session_id": room_code, "task_type": task.task_type,
                "created_at": task.created_at, "started_at": task.started_at,
                "finished_at": task.finished_at,
                "queue_wait_seconds": delta(task.started_at, task.created_at),
                "execution_seconds": task.duration_seconds,
                "cpu_time_seconds": telemetry.get("cpu_time_seconds"),
                "input_bytes": input_bytes,
                "worker_cpu_limit_millicores": telemetry.get("worker_cpu_limit_millicores"),
                "worker_memory_limit_mib": telemetry.get("worker_memory_limit_mib"),
                "worker_threads": telemetry.get("worker_threads"),
                "worker_replica_count": telemetry.get("worker_replica_count"),
                "cold_start": telemetry.get("cold_start"),
                "success": task.status == "succeeded", "status": task.status,
                "attempts": task.attempts, "audio_id": audio_id,
                "audio_duration_seconds": telemetry.get("audio_duration_seconds", result.get("duration")),
                "sample_rate_hz": telemetry.get("sample_rate_hz", result.get("sample_rate")),
                "input_channels": telemetry.get("input_channels", result.get("channels")),
                "n_fft": telemetry.get("n_fft"), "hop_length": telemetry.get("hop_length"),
                "analysis_method": params.get("method"),
                "analysis_start_seconds": params.get("start"), "analysis_end_seconds": params.get("end"),
                "model_version": (params.get("model", "tiny") + "@" + os.getenv("WHISPER_REVISION", "d90ca5fe260221311c53c58e660288d3deb8d356")) if task.task_type == "asr" else None,
                "beam_size": 1 if task.task_type == "asr" else None,
                "cpu_attribution": telemetry.get("cpu_attribution"),
                "transcription_segment_count_posthoc": len(result.get("segments", [])) if task.task_type == "asr" and result else None,
            }
            print(json.dumps(record, ensure_ascii=False))


if __name__ == "__main__":
    main()
