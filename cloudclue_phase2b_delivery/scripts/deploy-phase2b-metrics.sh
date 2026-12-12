#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
K=/usr/local/bin/k3s
[[ ${EUID} -eq 0 ]] || { echo 'sudo required for root-only K3s'; exit 2; }
guard() {
  local available
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  (( available >= 2097152 )) || { echo "Memory floor breached: $available KiB"; exit 2; }
  systemctl is-active --quiet correct-backend.service
  [[ $(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/) == 200 ]]
  systemctl is-active --quiet k3s
  echo "MemAvailable=${available}KiB protected_http=200"
}
guard
$K kubectl -n cloudclue get resourcequota cloudclue-budget
$K kubectl -n cloudclue get deployment api stft-worker asr-worker phase2a-prometheus
"$ROOT/scripts/phase2b-build-image.sh"
guard
for deployment in api stft-worker; do
  $K kubectl -n cloudclue patch deployment "$deployment" --type=merge \
    -p '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null}}}'
done
$K kubectl -n cloudclue set image deployment/api api=cloudclue-backend:vm132-p2b
$K kubectl -n cloudclue rollout status deployment/api --timeout=300s
guard
$K kubectl -n cloudclue set image deployment/stft-worker worker=cloudclue-backend:vm132-p2b
$K kubectl -n cloudclue rollout status deployment/stft-worker --timeout=300s
guard
for deployment in api stft-worker; do
  $K kubectl -n cloudclue patch deployment "$deployment" --type=merge \
    -p '{"spec":{"strategy":{"type":"RollingUpdate","rollingUpdate":{"maxSurge":"25%","maxUnavailable":"25%"}}}}'
done
api_ip=$($K kubectl -n cloudclue get svc api -o jsonpath='{.spec.clusterIP}')
metrics=$(curl -fsS --max-time 10 "http://$api_ip:8000/api/metrics")
for name in game_active_rooms_60s game_active_players_60s game_rooms_without_analysis_60s; do
  grep -q "^$name " <<< "$metrics" || { echo "Missing metric: $name"; exit 3; }
done
$K kubectl -n cloudclue get pods -o wide
$K kubectl -n cloudclue get resourcequota cloudclue-budget
guard
echo '[OK] Phase2B short-window metrics deployed; existing monitoring and ASR image reused.'
