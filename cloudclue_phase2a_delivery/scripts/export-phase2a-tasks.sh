#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
if [[ ${EUID} -ne 0 ]]; then echo '[STOP] Use sudo; kubeconfig remains root-only.'; exit 1; fi
manifest="$ROOT/experiments/phase2a/results-final/experiment_manifest.json"
out="$ROOT/experiments/phase2a/results-final/task-records.jsonl"
[[ -f "$manifest" ]] || { echo '[STOP] Workload manifest missing.'; exit 2; }
readarray -t bounds < <(python3 - "$manifest" <<'PY'
import json,sys
runs=json.load(open(sys.argv[1]))['runs']
print(min(run['started_at'] for run in runs))
print(max(run['finished_at'] for run in runs))
PY
)
[[ ${#bounds[@]} -eq 2 ]] || { echo '[STOP] Invalid workload time bounds.'; exit 2; }
/usr/local/bin/k3s kubectl -n cloudclue exec deployment/api -- \
  python phase2a_export.py --since "${bounds[0]}" --until "${bounds[1]}" > "$out"
chmod 0644 "$out"
echo "Exported $(wc -l < "$out") real database task rows to $out"
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_backend_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/
