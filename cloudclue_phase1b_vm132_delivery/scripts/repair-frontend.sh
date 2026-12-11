#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
K3S=/usr/local/bin/k3s
LOG="$ROOT/logs/repair-frontend.log"
mkdir -p "$ROOT/logs"
exec > >(tee -a "$LOG") 2>&1
if [[ ${EUID} -ne 0 ]]; then echo '[STOP] Run with sudo.'; exit 1; fi
check_host() {
  local available health
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  echo "MemAvailable=${available}KiB"
  if (( available < 2097152 )); then echo '[STOP] MemAvailable below 2GiB.'; exit 2; fi
  if ! systemctl is-active --quiet correct-backend.service; then echo '[STOP] Protected service inactive.'; exit 2; fi
  health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
  if [[ "$health" != 200 ]]; then echo "[STOP] Protected service HTTP $health."; exit 2; fi
}
check_host
"$ROOT/scripts/build-images.sh" frontend
check_host
"$K3S" kubectl -n cloudclue apply -f "$ROOT/deploy/k8s/overlays/vm132/frontend.yaml"
"$K3S" kubectl -n cloudclue rollout status deployment/frontend --timeout=180s
"$K3S" kubectl -n cloudclue get pods -l app=frontend -o wide
"$K3S" kubectl -n cloudclue get svc/frontend -o wide
check_host
echo '[OK] Frontend rollout completed; retry browser regression against the same room.'
