#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
K3S=/usr/local/bin/k3s
LOG="$ROOT/logs/worker-scaling-benchmark.log"
exec > >(tee -a "$LOG") 2>&1
if [[ ${EUID} -ne 0 ]]; then echo '[STOP] Run with sudo.'; exit 1; fi

check_host() {
  local available health
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  echo "MemAvailable=${available}KiB"
  if (( available < 2097152 )); then echo '[STOP] Available memory below 2GiB.'; exit 2; fi
  if ! systemctl is-active --quiet correct-backend.service; then echo '[STOP] Protected service inactive.'; exit 2; fi
  health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
  if [[ "$health" != 200 ]]; then echo "[STOP] Protected service HTTP $health."; exit 2; fi
}

restore() {
  echo 'Restoring ASR Deployment to one 500m CPU / 512Mi Worker.'
  "$K3S" kubectl -n cloudclue set resources deployment/asr-worker -c asr-worker --requests=cpu=250m,memory=384Mi --limits=cpu=500m,memory=512Mi || true
  "$K3S" kubectl -n cloudclue scale deployment/asr-worker --replicas=1 || true
  "$K3S" kubectl -n cloudclue rollout status deployment/asr-worker --timeout=600s || true
  check_host || true
}
trap restore EXIT

check_host
for workers in 1 2; do
  if [[ "$workers" == 1 ]]; then cpu=1000m; else cpu=500m; fi
  echo "===== $workers Worker(s), total ASR CPU limit 1000m ====="
  "$K3S" kubectl -n cloudclue set resources deployment/asr-worker -c asr-worker --requests=cpu=250m,memory=384Mi --limits="cpu=$cpu,memory=512Mi"
  "$K3S" kubectl -n cloudclue scale deployment/asr-worker --replicas="$workers"
  "$K3S" kubectl -n cloudclue rollout status deployment/asr-worker --timeout=600s
  "$K3S" kubectl -n cloudclue get pods -l app=asr-worker -o wide
  check_host
  for run in 1 2 3; do
    check_host
    echo "===== $workers Worker(s), independent run $run, 20 real ASR tasks ====="
    python3 "$ROOT/experiments/vm132_worker_scaling.py" \
      --api-url http://10.43.36.183:8000 --workers "$workers" --run-id "$run" --tasks 20 \
      --output-prefix "$ROOT/experiments/results/scaling-w${workers}-r${run}"
    check_host
  done
done
echo '[OK] Six independent runs completed. The EXIT trap restores the original ASR Deployment.'
