"""TARA cost models revised for the game domain (Phase 3A), dependency-free.

The Phase 2B TARA models were trained on 16 kHz LibriSpeech and are not used
here: the transfer audit showed they are worse than the mean baseline on real
game audio. The deployed models are fitted on the real game calibration split
with format-agnostic features only (duration, log duration, duration x CPU,
CPU fraction, threads); input size and sample rate are deliberately excluded
because they encode the audio format.

Weights are exported to JSON because the autoscaling host has no numpy/sklearn
outside the protected correction service's own environment, which is not reused.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

FEATURES = ["audio_duration_seconds", "log_duration", "duration_x_cpu", "cpu_frac", "worker_threads"]


def _linear(document: dict, values: list) -> float:
    return float(sum(c * v for c, v in zip(document["coef"], values)) + document["intercept"])


def _vector(duration: float, cpu_millicores: float, threads: int) -> list:
    cpu_frac = float(cpu_millicores) / 1000.0
    duration = max(0.0, float(duration))
    return [duration, math.log1p(duration), duration * cpu_frac, cpu_frac, float(threads)]


class CostModel:
    def __init__(self, directory: str, fallbacks: dict | None = None):
        self.directory = Path(directory)
        self.fallbacks = fallbacks or {}
        self.docs = {}
        for key, filename in (("cpu_time_seconds", "asr_cpu.json"), ("execution_seconds", "asr_exec.json")):
            path = self.directory / filename
            if path.is_file():
                self.docs[key] = json.loads(path.read_text(encoding="utf-8"))
        self.metadata = {}
        index = self.directory / "selected_models.json"
        if index.is_file():
            self.metadata = json.loads(index.read_text(encoding="utf-8"))

    def _predict(self, target: str, duration: float | None, cpu: float, threads: int,
                 fallback: float) -> tuple[float, str]:
        document = self.docs.get(target)
        if duration is None or not math.isfinite(duration) or duration <= 0:
            return fallback, "fallback_missing_duration"
        if document is None:
            return fallback, "fallback_missing_model"
        values = _vector(duration, cpu, threads)
        if document.get("train_max_duration_seconds") and duration > document["train_max_duration_seconds"]:
            raw = _linear(document["duration_fallback"], [duration])
            source = "game_duration_extrapolation"
        else:
            raw = _linear(document["format_free"], values)
            source = "game_calibrated_format_free"
        raw = min(max(raw, document["clip_low"]), document["clip_high"])
        return max(raw, 0.05), source + "+clip"

    def execution_seconds(self, duration: float | None, cpu: float, threads: int) -> tuple[float, str]:
        return self._predict("execution_seconds", duration, cpu, threads,
                             float(self.fallbacks.get("asr", 2.2)))

    def cpu_seconds(self, duration: float | None, cpu: float, threads: int) -> tuple[float, str]:
        return self._predict("cpu_time_seconds", duration, cpu, threads,
                             float(self.fallbacks.get("asr_cpu", 1.9)))


class StftCostModel:
    """STFT duration-only linear model (Phase 2B T1) with interval mean fallback."""

    def __init__(self, path: str, fallback_seconds: float = 0.09):
        self.document = None
        if Path(path).is_file():
            self.document = json.loads(Path(path).read_text(encoding="utf-8"))
        self.fallback = float(fallback_seconds)

    def execution_seconds(self, interval_seconds: float | None) -> tuple[float, str]:
        if interval_seconds is None or interval_seconds <= 0:
            return self.fallback, "fallback_missing_interval"
        if self.document is None:
            return self.fallback, "fallback_missing_model"
        value = _linear(self.document, [float(interval_seconds)])
        return max(0.02, value), "stft_duration_linear"
