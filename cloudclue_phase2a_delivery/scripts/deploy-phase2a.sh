#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
K3S=/usr/local/bin/k3s
K="$K3S kubectl -n cloudclue"
LOG="$ROOT/logs/phase2a-deploy.log"
exec > >(tee -a "$LOG") 2>&1
if [[ ${EUID} -ne 0 ]]; then echo '[STOP] Use sudo; K3s kubeconfig remains root-only.'; exit 1; fi

guard() {
  local available health
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  echo "MemAvailable=${available}KiB"
  if (( available < 2097152 )); then echo '[STOP] Memory below 2GiB floor.'; exit 2; fi
  systemctl is-active --quiet k3s || { echo '[STOP] K3s inactive.'; exit 2; }
  systemctl is-active --quiet correct-backend.service || { echo '[STOP] Protected service inactive.'; exit 2; }
  health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
  [[ "$health" == 200 ]] || { echo "[STOP] Protected service HTTP $health."; exit 2; }
}

guard
$K get deployment api stft-worker asr-worker
$K get statefulset mysql
$K get resourcequota cloudclue-budget
if $K get deployment phase2a-prometheus >/dev/null 2>&1; then
  echo '[INFO] Existing project Prometheus found; apply will update it.'
elif $K get service prometheus >/dev/null 2>&1; then
  echo '[STOP] A different prometheus Service already exists in cloudclue.'
  exit 2
fi

echo '===== Build and import only new API/STFT and ASR images ====='
"$ROOT/scripts/phase2a-build-images.sh"
guard

echo '===== Apply additive schema migration before new app image ====='
$K apply -f "$ROOT/deploy/k8s/phase2a/migrate-v3.yaml"
$K wait --for=condition=Complete job/cloudclue-migrate-v3 --timeout=300s
$K logs job/cloudclue-migrate-v3 --tail=20
guard

echo '===== Roll API, STFT, and ASR one by one ====='
$K set env deployment/api ENABLE_PHASE2A_EVIDENCE=1 PROMETHEUS_URL=http://prometheus:9090
$K rollout status deployment/api --timeout=300s
guard
$K set image deployment/api api=cloudclue-backend:vm132-p2a
$K rollout status deployment/api --timeout=300s
guard
$K set env deployment/stft-worker WORKER_CPU_LIMIT_MILLICORES=500 WORKER_MEMORY_LIMIT_MIB=512 WORKER_REPLICA_COUNT=1
$K rollout status deployment/stft-worker --timeout=300s
guard
$K set image deployment/stft-worker worker=cloudclue-backend:vm132-p2a
$K rollout status deployment/stft-worker --timeout=300s
guard
$K set resources deployment/asr-worker -c asr-worker --requests=cpu=500m,memory=384Mi --limits=cpu=1000m,memory=512Mi
$K rollout status deployment/asr-worker --timeout=600s
guard
$K set env deployment/asr-worker ENABLE_PHASE2A_EVIDENCE=1 WORKER_CPU_LIMIT_MILLICORES=1000 WORKER_MEMORY_LIMIT_MIB=512 WORKER_REPLICA_COUNT=1 WHISPER_CPU_THREADS=1
$K rollout status deployment/asr-worker --timeout=600s
guard
$K set image deployment/asr-worker asr-worker=cloudclue-asr-worker:vm132-p2a
$K rollout status deployment/asr-worker --timeout=600s
guard

echo '===== Install namespace-only monitoring ====='
$K apply -f "$ROOT/deploy/k8s/phase2a/monitoring.yaml"
$K rollout status deployment/phase2a-kube-exporter --timeout=300s
$K rollout status deployment/phase2a-prometheus --timeout=600s
$K get pods,pvc,svc -o wide
$K get resourcequota cloudclue-budget
guard

prom_ip=$($K get svc prometheus -o jsonpath='{.spec.clusterIP}')
api_ip=$($K get svc api -o jsonpath='{.spec.clusterIP}')
mkdir -p "$ROOT/experiments/phase2a"
printf '{"api_url":"http://%s:8000","prom_url":"http://%s:9090"}\n' "$api_ip" "$prom_ip" > "$ROOT/experiments/phase2a/runtime.json"
chmod 0644 "$ROOT/experiments/phase2a/runtime.json"
curl -fsS --max-time 10 "http://$api_ip:8000/api/health"
curl -fsS --max-time 10 "http://$api_ip:8000/api/metrics" | grep -E 'game_active_rooms|http_active_requests|game_events_total|cloudclue_container_cpu_usage_seconds_total' | head -n 12
curl -fsS --get --data-urlencode 'query=up' --max-time 10 "http://$prom_ip:9090/api/v1/query"
echo
guard
echo '[OK] Phase2A monitoring deployed. Next run a short workload smoke before eight full rounds.'
