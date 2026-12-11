"""Freeze the Phase 3C arrival traces and configuration (run before any load)."""
import hashlib
import json
from pathlib import Path

RATES = [0.2, 0.4, 0.6]
DURATION = 90
# Representative game mix: 5 duration buckets, 4 variants each (22.05 kHz game audio).
POOL = [f"speech-{bucket}-v{variant}" for bucket in ("05s", "10s", "20s", "30s", "60s") for variant in (1, 2, 3, 4)]


def main():
    out = Path(__file__).resolve().parent
    (out / "traces").mkdir(exist_ok=True)
    manifest = {"duration_seconds": DURATION, "rates": RATES, "pool": POOL, "traces": {}}
    for rate in RATES:
        count = int(round(rate * DURATION))
        tasks = [{"index": i, "offset_seconds": round(i / rate, 4), "audio_id": POOL[i % len(POOL)]}
                 for i in range(count)]
        name = f"rate_{rate:.1f}.json"
        path = out / "traces" / name
        path.write_text(json.dumps(tasks, indent=1) + "\n", encoding="utf-8")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest["traces"][name] = {"tasks": count, "sha256": digest}
    (out / "traces_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(manifest["traces"], indent=1))


if __name__ == "__main__":
    main()
