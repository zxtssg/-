#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
python3 "$ROOT/experiments/phase2b_export_prometheus.py" \
  --raw-dir "$ROOT/experiments/phase2b/results-formal" \
  --runtime "$ROOT/experiments/phase2a/runtime.json" \
  --out "$ROOT/experiments/phase2b/results-formal/prom-counters.json"
