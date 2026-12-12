#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
runtime="$ROOT/experiments/phase2a/runtime.json"
[[ -f "$runtime" ]] || { echo 'Missing Phase2A runtime URLs'; exit 2; }
readarray -t urls < <(python3 - "$runtime" <<'PY'
import json,sys
data=json.load(open(sys.argv[1]))
print(data['api_url'])
print(data['prom_url'])
PY
)
metrics=$(curl -fsS --max-time 10 "${urls[0]}/api/metrics")
for metric in game_active_rooms_60s game_active_players_60s game_rooms_without_analysis_60s; do
  grep -q "^$metric " <<< "$metrics" || { echo "Missing deployed metric $metric"; exit 3; }
done
result="$ROOT/experiments/phase2b/results-formal"
[[ ! -e "$result" ]] || { echo "Refusing to overwrite $result"; exit 3; }
mkdir -p "$result"
python3 "$ROOT/experiments/phase2b_workload.py" \
  --api-url "${urls[0]}" --prom-url "${urls[1]}" \
  --output-dir "$result" --duration 300 --repeats 6 --cooldown 65 \
  2>&1 | tee "$ROOT/experiments/phase2b/formal-console.log"
