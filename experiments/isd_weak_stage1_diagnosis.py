"""Stage-1/Stage-2 weak-event diagnosis on ISD train+validation only.

This experiment never opens test WAVs. It measures candidate-pool recall and
frozen baseline/temporal ranker performance across several injected SNRs.
"""
from pathlib import Path
import hashlib
import io
import json
import sys
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "experiments"))

import isd_weak_train_validation as tr
import stereo_locator_adaptive as det
import stereo_adaptive_ranker as ranker
from generate_ihta_low_alert_cases import audio_from_file

RATE = tr.RATE
CONDITIONS = tr.COND
SHAPES = tr.SHAPES
SNR_DB = (-15.0, -20.0, -25.0, -30.0)
ART = ROOT / "experiments" / "adaptive_study"
DATA = ROOT / "experiments" / "datasets" / "isd_expansion"
OUT = ART / "isd_weak_stage1_diagnosis.json"
BASE = json.loads((ART / "model.json").read_text(encoding="utf-8"))
TRAIN_REPORT = json.loads((ART / "isd_weak_train_validation.json").read_text(encoding="utf-8"))
TEMPORAL = TRAIN_REPORT["temporal_model"]
BASELINE_THRESHOLD = float(BASE["threshold"])
TEMPORAL_THRESHOLD = float(TRAIN_REPORT["temporal_threshold"])


def wav_bytes(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(np.asarray(pcm, dtype="<i2").tobytes())
    return buf.getvalue()


def build_at_snr(x, shape, condition, freq, start, channel, snr_db):
    """Build one controlled injection and measure the PCM16 SNR."""
    t = np.arange(len(x)) / RATE
    duration = 0.9
    end = start + duration
    local = np.clip(t - start, 0, duration)
    envelope = np.clip(np.minimum((t - start) / 0.06, (end - t) / 0.06), 0, 1)
    f0 = max(250.0, freq - 600.0)
    f1 = min(4800.0, freq + 600.0)
    if shape == "tone":
        template = envelope * np.sin(2 * np.pi * freq * t)
    elif shape == "pulse_train":
        gate = np.zeros(len(t))
        for pulse in range(6):
            a = start + pulse * 0.14
            b = a + 0.075
            gate = np.maximum(gate, np.clip(np.minimum((t - a) / 0.008, (b - t) / 0.008), 0, 1))
        template = gate * np.sin(2 * np.pi * freq * t)
    elif shape == "chirp":
        template = envelope * np.sin(2 * np.pi * (f0 * local + 0.5 * (f1 - f0) * local**2 / duration))
    else:
        raise ValueError(shape)

    a = int(start * RATE)
    b = min(len(x), int(end * RATE))
    noise_rms = float(np.sqrt(np.mean(x[a:b, channel] ** 2)))
    target_rms = float(np.sqrt(np.mean(template[a:b] ** 2)))
    if min(noise_rms, target_rms) < 1e-9:
        raise ValueError("silent clip/window")
    amplitude = noise_rms * 10 ** (snr_db / 20.0) / target_rms
    injected = x.copy()
    injected[:, channel] += amplitude * template
    scale = 0.95 / max(float(np.max(np.abs(x))), float(np.max(np.abs(injected))), 1e-12)
    gain = np.ones(2)
    if condition == "left_055":
        gain[0] = 0.55
    elif condition == "right_055":
        gain[1] = 0.55
    background_pcm = (np.clip(x * scale * gain, -0.98, 0.98) * 32767).astype("<i2")
    signal_pcm = (np.clip(injected * scale * gain, -0.98, 0.98) * 32767).astype("<i2")
    measured = 20 * np.log10(
        (np.sqrt(np.mean((signal_pcm[a:b, channel].astype(float) - background_pcm[a:b, channel].astype(float)) ** 2)) + 1e-12)
        / (np.sqrt(np.mean(background_pcm[a:b, channel].astype(float) ** 2)) + 1e-12)
    )
    if not np.isfinite(measured) or abs(measured - snr_db) > 1.0:
        raise ValueError(f"PCM16 SNR out of tolerance: wanted={snr_db}, measured={measured}")
    truth = {
        "start": start,
        "end": end,
        "frequency_hz": freq,
        "channel": ("left", "right")[channel],
        "frequency_min_hz": f0,
        "frequency_max_hz": f1,
        "snr_db": float(measured),
    }
    return wav_bytes(signal_pcm), truth


def rank_percentile(scores, hit_indices):
    if not hit_indices or not scores:
        return None, None
    order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    positions = {index: rank + 1 for rank, index in enumerate(order)}
    best_rank = min(positions[index] for index in hit_indices)
    return int(best_rank), float(best_rank / len(scores))


def run_case(audio, shape, condition, freq, start, channel, snr_db):
    raw, truth = build_at_snr(audio, shape, condition, freq, start, channel, snr_db)
    lists = det.candidate_lists(raw, profile="sensitive", limit=24)
    pool = det.pool(lists["original"], lists["adjusted"], max_candidates=48)
    signal_audio, _ = det.read_audio(raw)
    features = [tr.vector(candidate, signal_audio).tolist() for candidate in pool]
    labels = [int(tr.is_hit(candidate, truth, shape)) for candidate in pool]
    baseline_scores = ranker.scores(pool, BASE)
    row = {"features": features}
    temporal_scores = tr.scores(row, TEMPORAL)
    hit_indices = [index for index, label in enumerate(labels) if label]
    baseline_rank, baseline_percentile = rank_percentile(baseline_scores, hit_indices)
    temporal_rank, temporal_percentile = rank_percentile(temporal_scores, hit_indices)

    def result(scores, threshold):
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:3]
        top3 = any(labels[index] for index in order)
        final = any(labels[index] and scores[index] > threshold for index in order)
        return top3, final

    baseline_top3, baseline_final = result(baseline_scores, BASELINE_THRESHOLD)
    temporal_top3, temporal_final = result(temporal_scores, TEMPORAL_THRESHOLD)
    return {
        "snr_db_requested": snr_db,
        "snr_db_measured": truth["snr_db"],
        "shape": shape,
        "condition": condition,
        "candidate_count": len(pool),
        "candidate_pool_hit": bool(hit_indices),
        "candidate_hit_count": len(hit_indices),
        "baseline_best_hit_rank": baseline_rank,
        "baseline_best_hit_rank_percentile": baseline_percentile,
        "temporal_best_hit_rank": temporal_rank,
        "temporal_best_hit_rank_percentile": temporal_percentile,
        "baseline_top3_hit": bool(baseline_top3),
        "baseline_final_hit": bool(baseline_final),
        "temporal_top3_hit": bool(temporal_top3),
        "temporal_final_hit": bool(temporal_final),
    }


def summarize(cases):
    count = len(cases)
    if not count:
        return {"cases": 0}

    def mean_or_none(key):
        values = [row[key] for row in cases if row[key] is not None]
        return None if not values else float(np.mean(values))

    return {
        "cases": count,
        "candidate_pool_hits": int(sum(row["candidate_pool_hit"] for row in cases)),
        "candidate_pool_recall": float(np.mean([row["candidate_pool_hit"] for row in cases])),
        "mean_candidate_count": float(np.mean([row["candidate_count"] for row in cases])),
        "mean_candidate_hit_count": float(np.mean([row["candidate_hit_count"] for row in cases])),
        "mean_baseline_best_hit_rank_percentile": mean_or_none("baseline_best_hit_rank_percentile"),
        "mean_temporal_best_hit_rank_percentile": mean_or_none("temporal_best_hit_rank_percentile"),
        "baseline_top3_hits": int(sum(row["baseline_top3_hit"] for row in cases)),
        "baseline_top3_rate": float(np.mean([row["baseline_top3_hit"] for row in cases])),
        "baseline_final_hits": int(sum(row["baseline_final_hit"] for row in cases)),
        "baseline_final_rate": float(np.mean([row["baseline_final_hit"] for row in cases])),
        "temporal_top3_hits": int(sum(row["temporal_top3_hit"] for row in cases)),
        "temporal_top3_rate": float(np.mean([row["temporal_top3_hit"] for row in cases])),
        "temporal_final_hits": int(sum(row["temporal_final_hit"] for row in cases)),
        "temporal_final_rate": float(np.mean([row["temporal_final_hit"] for row in cases])),
    }


def grouped_summary(cases, keys):
    groups = {}
    for case in cases:
        key = tuple(case[key] for key in keys)
        groups.setdefault(key, []).append(case)
    result = {}
    for key, group in sorted(groups.items(), key=lambda item: item[0]):
        result["|".join(str(value) for value in key)] = summarize(group)
    return result


def main():
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    allowed = [item for item in manifest["files"] if item["split"] in ("train", "validation")]
    assert len(allowed) == 24
    assert not any(item["split"] == "test" for item in allowed)
    groups = {(item["city"], item["location_group"]) for item in allowed}
    assert len(groups) == 6
    cases = []
    measured = []
    for item in allowed:
        path = DATA / item["file"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == item["sha256"]
        audio = audio_from_file(path)
        for offset in (0, 9, 18):
            clip = audio[offset * RATE : (offset + 8) * RATE]
            assert len(clip) == 8 * RATE
            seed = int.from_bytes(hashlib.sha256(f"isd-stage1-v1:{digest}:{offset}".encode()).digest()[:8], "big")
            rng = np.random.default_rng(seed)
            freq = float(rng.uniform(450, 3900))
            start = float(rng.uniform(2.0, 5.7))
            channel = int(rng.integers(0, 2))
            for snr_db in SNR_DB:
                for condition in CONDITIONS:
                    for shape in SHAPES:
                        result = run_case(clip, shape, condition, freq, start, channel, snr_db)
                        measured.append(result["snr_db_measured"])
                        result.update({
                            "split": item["split"],
                            "city": item["city"],
                            "location_group": item["location_group"],
                            "source": Path(item["file"]).stem,
                            "offset_s": offset,
                        })
                        cases.append(result)
        print("SOURCE_DIAGNOSED", item["split"], item["city"], item["location_group"], Path(item["file"]).stem, flush=True)

    snr_calibration = {
        "count": len(measured),
        "min_db_error": float(min(measured) - min(SNR_DB)),
        "max_db_error": float(max(measured) - max(SNR_DB)),
        "mean_measured_db": float(np.mean(measured)),
        "min_measured_db": float(min(measured)),
        "max_measured_db": float(max(measured)),
    }
    report = {
        "note": "Stage-1 candidate-pool diagnosis only. Train and validation WAVs were opened; test WAVs were not opened. All targets are synthetic and correlated within source recordings.",
        "data": "ISD v1.0.1-alpha",
        "opened_splits": ["train", "validation"],
        "opened_recordings": len(allowed),
        "opened_location_groups": sorted([list(group) for group in groups]),
        "snr_db_requested": list(SNR_DB),
        "snr_calibration": snr_calibration,
        "baseline_threshold": BASELINE_THRESHOLD,
        "temporal_threshold": TEMPORAL_THRESHOLD,
        "target_case_count": len(cases),
        "overall": summarize(cases),
        "by_snr_shape": grouped_summary(cases, ["snr_db_requested", "shape"]),
        "by_split_snr_shape": grouped_summary(cases, ["split", "snr_db_requested", "shape"]),
        "by_snr_condition_shape": grouped_summary(cases, ["snr_db_requested", "condition", "shape"]),
        "cases": cases,
    }
    if OUT.exists():
        raise FileExistsError(OUT)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("STAGE1_DIAGNOSIS_OK", len(cases), "target cases", "recordings", len(allowed), "snr", list(SNR_DB))
    for snr in SNR_DB:
        for shape in SHAPES:
            key = f"{snr}|{shape}"
            item = report["by_snr_shape"][key]
            print("CURVE", key, "stage1", item["candidate_pool_recall"], "base", item["baseline_final_rate"], "temporal", item["temporal_final_rate"])


if __name__ == "__main__":
    main()
