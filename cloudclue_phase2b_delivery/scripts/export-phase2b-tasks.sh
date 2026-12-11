#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
if [[ ${EUID} -ne 0 ]]; then echo '[STOP] Use sudo; kubeconfig remains root-only.'; exit 1; fi
manifest="$ROOT/experiments/phase2b/results-formal/experiment_manifest.json"
out="$ROOT/experiments/phase2b/results-formal/task-records.jsonl"
[[ -f "$manifest" ]] || { echo '[STOP] Workload manifest missing.'; exit 2; }
if pgrep -f '[p]hase2b_workload.py' >/dev/null; then
  echo '[STOP] Formal workload is still running.'; exit 2
fi
readarray -t bounds < <(python3 - "$manifest" <<'PY'
import json,sys
runs=json.load(open(sys.argv[1]))['runs']
if len(runs) != 24 or any(run['snapshot_count'] != 30 or run['failures'] for run in runs):
    raise SystemExit('Expected 24 successful, complete formal runs')
print(min(run['started_at'] for run in runs))
print(max(run['finished_at'] for run in runs))
PY
)
[[ ${#bounds[@]} -eq 2 ]] || { echo '[STOP] Invalid workload time bounds.'; exit 2; }
api_ip=$(/usr/local/bin/k3s kubectl -n cloudclue get svc api -o jsonpath='{.spec.clusterIP}')
metrics=$(curl -fsS --max-time 10 "http://$api_ip:8000/api/metrics")
for metric in analysis_pending_tasks analysis_running_tasks; do
  grep -q "^$metric 0$" <<< "$metrics" || { echo "[STOP] $metric has not drained."; exit 2; }
done
/usr/local/bin/k3s kubectl -n cloudclue exec deployment/api -- \
  python phase2a_export.py --since "${bounds[0]}" --until "${bounds[1]}" > "$out.tmp"
mv -f "$out.tmp" "$out"
chmod 0644 "$out"
echo "Exported $(wc -l < "$out") real database task rows to $out"
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_backend_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/

