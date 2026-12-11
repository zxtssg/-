"""Combine only successful independent real workload runs; retain abort logs separately."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--first", required=True)
    parser.add_argument("--retry", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    first, retry, out = map(Path, (args.first, args.retry, args.out))
    if out.exists():
        raise SystemExit(f"Refusing to overwrite {out}")
    first_manifest = json.loads((first / "experiment_manifest.json").read_text(encoding="utf-8"))
    retry_manifest = json.loads((retry / "experiment_manifest.json").read_text(encoding="utf-8"))
    selected = []
    for manifest in (first_manifest, retry_manifest):
        for index, run in enumerate(manifest["runs"]):
            if not run["failures"]:
                selected.append({**run, "effective_seed_audit_only": manifest["seed"] + index})
    expected = {f"{scenario}-r{repeat}" for scenario in
                ("A_stable", "B_ramp", "C_analysis_burst", "D_mixed") for repeat in (1, 2)}
    if {run["experiment_id"] for run in selected} != expected or len(selected) != 8:
        raise SystemExit("Refusing merge: eight unique successful A/B/C/D rounds are required")
    for source in (first, retry):
        manifest = first_manifest if source == first else retry_manifest
        for run in manifest["runs"]:
            if run["failures"]:
                continue
            name = run["experiment_id"]
            for suffix in ("api-events", "snapshots", "prom-raw", "rooms"):
                path = source / f"{name}-{suffix}.jsonl"
                if not path.is_file():
                    raise SystemExit(f"Missing {path}")
    out.mkdir(parents=True)
    for source in (first, retry):
        manifest = first_manifest if source == first else retry_manifest
        for run in manifest["runs"]:
            if run["failures"]:
                continue
            name = run["experiment_id"]
            for suffix in ("api-events", "snapshots", "prom-raw", "rooms"):
                path = source / f"{name}-{suffix}.jsonl"
                shutil.copy2(path, out / path.name)
    merged = {key: value for key, value in first_manifest.items() if key != "runs"}
    merged["runs"] = selected
    merged["retry_seed_audit_only"] = retry_manifest["seed"]
    merged["aborted_runs_excluded"] = [run["experiment_id"] for run in first_manifest["runs"]
                                        if run["failures"]]
    (out / "experiment_manifest.json").write_text(
        json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"combined_successful_runs": len(selected),
                      "snapshots": sum(run["snapshot_count"] for run in selected),
                      "stft_submissions": sum(run["stft_submissions"] for run in selected),
                      "asr_submissions": sum(run["asr_submissions"] for run in selected),
                      "aborted_runs_excluded": merged["aborted_runs_excluded"]}))


if __name__ == "__main__":
    main()
