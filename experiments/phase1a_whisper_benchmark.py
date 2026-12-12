"""Benchmark 20 distinct TTS WAV files on one-thread and two-thread CPU arms."""
from __future__ import annotations

import csv
import difflib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
CORPUS = ROOT / "experiments" / "phase1a_audio"
DELIVERY = ROOT / "cloudclue_phase1a_delivery"
OUT = DELIVERY / "whisper_benchmark.csv"
LOG = DELIVERY / "logs" / "whisper_benchmark.json"
sys.path.insert(0, str(BACKEND))


def normalized_words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9\s]", " ", text.casefold()).split()


def normalized_chars(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def error_rate(reference: str, hypothesis: str) -> float | None:
    if not reference:
        return None
    # Standard Levenshtein edit distance; enough for the short experimental corpus.
    previous = list(range(len(hypothesis) + 1))
    for i, left in enumerate(reference, 1):
        current = [i]
        for j, right in enumerate(hypothesis, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                previous[j - 1] + (left != right)))
        previous = current
    return previous[-1] / len(reference)


def run_cold_process_load(threads: int) -> list[dict[str, object]]:
    samples = []
    for sample_no in range(1, 4):
        env = os.environ.copy()
        env["WHISPER_CPU_THREADS"] = str(threads)
        env["WHISPER_CACHE_DIR"] = str(ROOT / "model-cache" / "huggingface")
        started = time.perf_counter()
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--load-only"],
            cwd=BACKEND, env=env, text=True, capture_output=True, check=True)
        elapsed = time.perf_counter() - started
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        result.update({"cpu_threads": threads, "sample_no": sample_no,
            "fresh_process_start_to_ready_seconds": elapsed,
            "model_revision": result["model_version"].split("@", 1)[-1]})
        samples.append(result)
    return samples


def load_only() -> None:
    from ai_services.asr import ASRService
    process = psutil.Process()
    before = process.memory_info().rss
    service = ASRService.load()
    after = process.memory_info().rss
    print(json.dumps({"model_load_seconds": service.loading_seconds,
        "rss_before_bytes": before, "rss_after_load_bytes": after,
        "rss_delta_bytes": after - before, "model_version": service.model_version}))


def main() -> None:
    catalog = json.loads((CORPUS / "catalog.json").read_text(encoding="utf-8-sig"))
    inputs = []
    for item in catalog:
        path = CORPUS / f"{item['audio_id']}.wav"
        if not path.is_file():
            raise FileNotFoundError(path)
        inputs.append((path, item))

    startup_rows = []
    rows: list[dict[str, object]] = []
    for threads in (1, 2):
        startup_rows.extend(run_cold_process_load(threads))
        os.environ["WHISPER_CPU_THREADS"] = str(threads)
        import ai_services.asr as asr_module
        asr_module.CPU_THREADS = threads
        service = asr_module.ASRService.load()
        process = psutil.Process()
        idle_rss = process.memory_info().rss
        for path, item in inputs:
            peak = [idle_rss]
            sampling = True
            def monitor() -> None:
                while sampling:
                    try:
                        peak[0] = max(peak[0], process.memory_info().rss)
                    except psutil.Error:
                        pass
                    time.sleep(0.01)
            watcher = threading.Thread(target=monitor, daemon=True)
            watcher.start()
            cpu_before = process.cpu_times()
            rss_before = process.memory_info().rss
            started = time.perf_counter()
            transcript = service.transcribe(path)
            wall = time.perf_counter() - started
            cpu_after = process.cpu_times()
            rss_after = process.memory_info().rss
            sampling = False
            watcher.join()
            predicted = transcript["transcription"]
            reference = item["reference_text"]
            ref_words = normalized_words(reference)
            hyp_words = normalized_words(predicted)
            ref_chars = normalized_chars(reference)
            hyp_chars = normalized_chars(predicted)
            wer = error_rate(ref_words, hyp_words)
            cer = error_rate(ref_chars, hyp_chars)
            duration = float(transcript["audio_duration"])
            rows.append({
                "audio_id": item["audio_id"], "audio_duration_seconds": duration,
                "input_size_bytes": path.stat().st_size, "sample_rate": item["sample_rate"],
                "language": transcript["language"], "model_name": "faster-whisper-tiny-multilingual",
                "model_version": transcript["model_version"], "device": "cpu",
                "compute_type": "int8", "cpu_threads": threads, "worker_concurrency": 1,
                "cold_or_warm": "warm_model_fresh_unique_audio", "model_loading_time_seconds": "",
                "execution_time_seconds": wall, "service_execution_seconds": transcript["execution_time"],
                "queue_wait_time_seconds": "", "end_to_end_time_seconds": wall,
                "cpu_time_seconds": (cpu_after.user + cpu_after.system) - (cpu_before.user + cpu_before.system),
                "idle_rss_bytes": idle_rss, "loaded_rss_bytes": idle_rss,
                "peak_rss_bytes_sampled_10ms": peak[0], "rss_before_bytes": rss_before,
                "rss_after_bytes": rss_after, "success": True,
                "reference_text": reference, "predicted_text": predicted,
                "wer": wer, "cer": cer, "rtf": wall / duration if duration else None,
                "language_probability": transcript["language_probability"],
                "segment_count": len(transcript["segments"]),
            })
    DELIVERY.mkdir(parents=True, exist_ok=True)
    (DELIVERY / "logs").mkdir(parents=True, exist_ok=True)
    for path, data in ((OUT, rows), (DELIVERY / "model_startup_benchmark.csv", startup_rows)):
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)
    (DELIVERY / "transcription_examples.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    LOG.write_text(json.dumps({"thread_arms": [1, 2], "inference_instances": len(rows),
        "fresh_process_model_load_samples": len(startup_rows),
        "corpus": "20 distinct original English speech WAVs generated locally with Microsoft Zira TTS; four variants per duration bucket",
        "cache_note": "Each audio is unique by text/audio_id. Same immutable model files were already cached; OS file cache may be warm between arms.",
        "accuracy_normalization": "English WER lowercases, strips punctuation, collapses whitespace; CER lowercases and strips all non-alphanumeric characters. References are exact TTS input text.",
        "peak_memory_method": "RSS sampled every 10 ms during inference; brief peaks may be missed.",
        "startup_samples": startup_rows, "runs": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"inference_rows": len(rows), "fresh_process_loads": len(startup_rows),
        "benchmark_csv": str(OUT), "startup_csv": str(DELIVERY / "model_startup_benchmark.csv")}, indent=2))


if __name__ == "__main__":
    if "--load-only" in sys.argv:
        load_only()
    else:
        main()
