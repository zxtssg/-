from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODEL_NAME = os.getenv("WHISPER_MODEL", "tiny")
MODEL_REVISION = os.getenv("WHISPER_REVISION", "d90ca5fe260221311c53c58e660288d3deb8d356")
DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
CPU_THREADS = max(1, int(os.getenv("WHISPER_CPU_THREADS", "1")))
NUM_WORKERS = 1
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[2] / "model-cache" / "huggingface"


@dataclass
class ASRService:
    model: Any
    loading_seconds: float
    model_version: str

    @classmethod
    def load(cls) -> "ASRService":
        from faster_whisper import WhisperModel
        from huggingface_hub import snapshot_download

        started = time.perf_counter()
        model_path = snapshot_download(
            repo_id="Systran/faster-whisper-tiny",
            revision=MODEL_REVISION,
            cache_dir=os.getenv("WHISPER_CACHE_DIR", str(DEFAULT_CACHE_DIR)),
        )
        model = WhisperModel(
            model_path,
            device=DEVICE,
            compute_type=COMPUTE_TYPE,
            cpu_threads=CPU_THREADS,
            num_workers=NUM_WORKERS,
            download_root=os.getenv("WHISPER_CACHE_DIR", str(DEFAULT_CACHE_DIR)),
        )
        return cls(model, time.perf_counter() - started, f"{MODEL_NAME}@{MODEL_REVISION}")

    def transcribe(self, audio_path: Path) -> dict[str, Any]:
        started = time.perf_counter()
        segments, info = self.model.transcribe(
            str(audio_path),
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        # faster-whisper yields segments lazily, so consume them inside the timer.
        output = [
            {"start": float(s.start), "end": float(s.end), "text": s.text.strip()}
            for s in segments
        ]
        return {
            "transcription": " ".join(s["text"] for s in output).strip(),
            "segments": output,
            "language": info.language,
            "language_probability": float(info.language_probability),
            "audio_duration": float(info.duration),
            "execution_time": time.perf_counter() - started,
            "model_version": self.model_version,
            "device": DEVICE,
            "compute_type": COMPUTE_TYPE,
            "cpu_threads": CPU_THREADS,
        }
