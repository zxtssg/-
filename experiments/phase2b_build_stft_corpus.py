"""Build the Phase 2B STFT cost corpus: 12 independent sources as 16 kHz mono WAV.

The game STFT endpoint can only analyse the built-in 8 s story clip. TARA needs
independent sources and different analysis parameters, so the same LibriSpeech
speakers already used by the ASR arms are re-encoded here as WAV (the worker
image decodes WAV with the standard library only).
"""
import argparse
import json
from pathlib import Path

import numpy as np
import soundfile as sf

# Chosen to span short/medium/long speakers from the audited 40-source catalog.
SELECTED = [
    "speech-p2b-121", "speech-p2b-260", "speech-p2b-908", "speech-p2b-1188",
    "speech-p2b-1995", "speech-p2b-237", "speech-p2b-2961", "speech-p2b-4970",
    "speech-p2b-5639", "speech-p2b-6829", "speech-p2b-8224", "speech-p2b-3570",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", required=True)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    source, out = Path(args.source_dir), Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    catalog = {item["audio_id"]: item for item in json.loads(Path(args.catalog).read_text(encoding="utf-8"))}
    rows = []
    for audio_id in SELECTED:
        item = catalog[audio_id]
        audio, rate = sf.read(source / f"{audio_id}.flac", dtype="float64", always_2d=True)
        audio = audio.mean(axis=1)
        if rate != 16000:
            raise ValueError(f"{audio_id}: unexpected sample rate {rate}")
        peak = np.max(np.abs(audio)) or 1.0
        scaled = np.clip(audio / peak * 0.89, -1, 1)
        target = out / f"stft-{audio_id[len('speech-p2b-'):]}.wav"
        sf.write(target, (scaled * 32767).astype("<i2"), rate, subtype="PCM_16", format="WAV")
        rows.append({
            "audio_id": target.stem,
            "source_id": item["source_id"],
            "original_audio_id": audio_id,
            "original_path": item["original_path"],
            "duration_seconds": round(len(scaled) / rate, 6),
            "sample_rate": rate,
            "channels": 1,
            "input_size_bytes": target.stat().st_size,
            "license": item["license"],
            "source_url": item["source_url"],
        })
    (out / "catalog.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"sources": len(rows), "durations": [row["duration_seconds"] for row in rows]}))


if __name__ == "__main__":
    main()
