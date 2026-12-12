"""Freeze the Phase 3D dynamic arrival trace (240 s: 0.2 -> 0.6 -> 0.2 tasks/s)."""
import hashlib
import json
from pathlib import Path

SEGMENTS = [(0, 45, 0.2), (45, 135, 0.6), (135, 240, 0.2)]
POOL = [f"speech-{b}-v{v}" for b in ("05s", "10s", "20s", "30s", "60s") for v in (1, 2, 3, 4)]


def main():
    out = Path(__file__).resolve().parent
    (out / "traces").mkdir(exist_ok=True)
    tasks = []
    index = 0
    for start, end, rate in SEGMENTS:
        moment = start
        while moment < end - 1e-9:
            tasks.append({"index": index, "offset_seconds": round(moment, 4), "audio_id": POOL[index % len(POOL)]})
            index += 1
            moment += 1.0 / rate
    path = out / "traces" / "dynamic_240s.json"
    path.write_text(json.dumps(tasks, indent=1) + "\n", encoding="utf-8")
    manifest = {"segments": SEGMENTS, "tasks": len(tasks), "pool": POOL,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "duration_seconds": 240, "frozen_at": "2026-12-11T01:58:00Z"}
    (out / "traces_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps({"tasks": len(tasks), "sha256": manifest["sha256"]}))


if __name__ == "__main__":
    main()
