"""Freeze the Phase 3E two-burst trace (gap = 65 s, same rates as Phase 3C/3D)."""
import hashlib
import json
from pathlib import Path

SEGMENTS = [(0, 60, 0.6), (60, 125, 0.2), (125, 185, 0.6), (185, 240, 0.2)]
POOL = [f"speech-{b}-v{v}" for b in ("05s", "10s", "20s", "30s", "60s") for v in (1, 2, 3, 4)]


def main():
    out = Path(__file__).resolve().parent
    (out / "traces").mkdir(exist_ok=True)
    tasks, index = [], 0
    for start, end, rate in SEGMENTS:
        moment = start
        while moment < end - 1e-9:
            tasks.append({"index": index, "offset_seconds": round(moment, 4), "audio_id": POOL[index % len(POOL)]})
            index += 1
            moment += 1.0 / rate
    path = out / "traces" / "two_bursts_240s.json"
    path.write_text(json.dumps(tasks, indent=1) + "\n", encoding="utf-8")
    manifest = {"segments": SEGMENTS, "tasks": len(tasks), "duration_seconds": 240,
                "gap_seconds": 65, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (out / "traces_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps({"tasks": len(tasks), "sha256": manifest["sha256"]}))


if __name__ == "__main__":
    main()
