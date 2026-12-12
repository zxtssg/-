#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
runtime="$ROOT/experiments/phase2a/runtime.json"
[[ -f "$runtime" ]] || { echo '[STOP] Phase2A deployment runtime.json missing.'; exit 2; }
readarray -t urls < <(python3 - "$runtime" <<'PY'
import json,sys
data=json.load(open(sys.argv[1]))
print(data['api_url'])
print(data['prom_url'])
PY
)
[[ ${#urls[@]} -eq 2 ]] || { echo '[STOP] Invalid runtime.json.'; exit 2; }
mkdir -p "$ROOT/experiments/phase2a/results"
python3 "$ROOT/experiments/phase2a_workload.py" \
  --api-url "${urls[0]}" --prom-url "${urls[1]}" \
  --output-dir "$ROOT/experiments/phase2a/results" \
  --duration 300 --rooms-per-run 8 --seed 20261209 \
  2>&1 | tee "$ROOT/experiments/phase2a/results/workload-console.log"
