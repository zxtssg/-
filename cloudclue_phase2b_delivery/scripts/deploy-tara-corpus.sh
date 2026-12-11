#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
K=/usr/local/bin/k3s
[[ ${EUID} -eq 0 ]] || { echo 'sudo required for root-only K3s'; exit 2; }
guard() {
  local available
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  (( available >= 2097152 )) || { echo 'Memory floor breached'; exit 2; }
  systemctl is-active --quiet correct-backend.service
  [[ $(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/) == 200 ]]
  systemctl is-active --quiet k3s
  echo "MemAvailable=${available}KiB protected_http=200"
}
guard
if pgrep -f '[p]hase2b_workload.py' >/dev/null; then
  echo 'Formal BALP workload is still running; refusing image rollout.'
  exit 3
fi
[[ -f "$ROOT/backend/case_data/phase2b/catalog.json" ]] || { echo '40-source corpus missing'; exit 3; }
api_ip=$($K kubectl -n cloudclue get svc api -o jsonpath='{.spec.clusterIP}')
metrics=$(curl -fsS --max-time 10 "http://$api_ip:8000/api/metrics")
for metric in analysis_pending_tasks analysis_running_tasks; do
  grep -q "^$metric 0$" <<< "$metrics" || { echo "Outstanding $metric; refusing rollout"; exit 3; }
done
$K kubectl -n cloudclue get resourcequota cloudclue-budget
old_api_image=$($K kubectl -n cloudclue get deployment api -o jsonpath='{.spec.template.spec.containers[0].image}')
old_asr_image=$($K kubectl -n cloudclue get deployment asr-worker -o jsonpath='{.spec.template.spec.containers[0].image}')
if [[ "$old_api_image" == cloudclue-backend:vm132-p2b-corpus ||
      "$old_asr_image" == cloudclue-asr-worker:vm132-p2b-corpus ]]; then
  echo 'Corpus deployment already started; inspect state before rerunning.'
  exit 3
fi
bash "$ROOT/scripts/phase2b-build-corpus-images.sh"
guard
rollback() {
  echo '[ROLLBACK] Restoring the prior CloudClue API and ASR images.'
  $K kubectl -n cloudclue set image deployment/api "api=$old_api_image" || true
  $K kubectl -n cloudclue set env deployment/api ENABLE_PHASE2B_EVIDENCE- || true
  $K kubectl -n cloudclue set image deployment/asr-worker "asr-worker=$old_asr_image" || true
  $K kubectl -n cloudclue set env deployment/asr-worker ENABLE_PHASE2B_EVIDENCE- PHASE2B_TASK_MEMORY_SAMPLING- || true
  $K kubectl -n cloudclue rollout status deployment/api --timeout=300s || true
  $K kubectl -n cloudclue rollout status deployment/asr-worker --timeout=600s || true
  for deployment in api asr-worker; do
    $K kubectl -n cloudclue patch deployment "$deployment" --type=merge \
      -p '{"spec":{"strategy":{"type":"RollingUpdate","rollingUpdate":{"maxSurge":"25%","maxUnavailable":"25%"}}}}' || true
  done
}
trap rollback ERR
for deployment in api asr-worker; do
  $K kubectl -n cloudclue patch deployment "$deployment" --type=merge \
    -p '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null}}}'
done
$K kubectl -n cloudclue set env deployment/api ENABLE_PHASE2B_EVIDENCE=1
$K kubectl -n cloudclue set image deployment/api api=cloudclue-backend:vm132-p2b-corpus
$K kubectl -n cloudclue rollout status deployment/api --timeout=300s
guard
$K kubectl -n cloudclue set env deployment/asr-worker ENABLE_PHASE2B_EVIDENCE=1 PHASE2B_TASK_MEMORY_SAMPLING=1
$K kubectl -n cloudclue set image deployment/asr-worker asr-worker=cloudclue-asr-worker:vm132-p2b-corpus
$K kubectl -n cloudclue rollout status deployment/asr-worker --timeout=600s
guard
for deployment in api asr-worker; do
  $K kubectl -n cloudclue patch deployment "$deployment" --type=merge \
    -p '{"spec":{"strategy":{"type":"RollingUpdate","rollingUpdate":{"maxSurge":"25%","maxUnavailable":"25%"}}}}'
done
$K kubectl -n cloudclue get deployments api asr-worker
$K kubectl -n cloudclue get resourcequota cloudclue-budget
guard
trap - ERR
echo '[OK] Speaker-disjoint Phase2B corpus deployed for later real API and Worker experiments.'
