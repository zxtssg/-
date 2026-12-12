#!/bin/bash
# QUEUE vs TARA preliminary comparison (detached; logs every step with timestamps).
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3a/comparison
mkdir -p "$OUT"
LOG=$OUT/progress.log
: > "$OUT/runs.csv"
echo "run_id,controller,scenario,repeat,started_at,finished_at,submitted" >> "$OUT/runs.csv"
export KUBECONFIG=/dev/null

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$LOG"; }

reset_pool() {
  $K --request-timeout=20s scale deployment/asr-worker --replicas=1 >/dev/null 2>&1
  $K --request-timeout=20s scale deployment/stft-worker --replicas=1 >/dev/null 2>&1
  for _ in $(seq 1 40); do
    ready=$($K --request-timeout=10s get deploy asr-worker stft-worker -o jsonpath='{range .items[*]}{.status.readyReplicas}{" "}{end}' 2>/dev/null)
    [ "$ready" = "1 1 " ] && return 0
    sleep 2
  done
  log "WARN reset_pool timeout ready=[$ready]"
  return 0
}

spec_for() {
  case "$1" in
    duration_mix) echo '{"asr":["speech-05s-v2","speech-05s-v3","speech-05s-v4","speech-60s-v3","speech-60s-v4","speech-60s-v1"]}' ;;
    whisper_burst) echo '{"asr":["speech-30s-v1","speech-30s-v1","speech-30s-v1","speech-30s-v1","speech-30s-v1","speech-30s-v1","speech-30s-v1","speech-30s-v1"]}' ;;
    mixed) echo '{"asr":["speech-20s-v1","speech-20s-v2","speech-20s-v3"],"stft":[{"end":8,"method":"mix"},{"end":4,"method":"left"},{"end":2,"method":"difference"}]}' ;;
  esac
}

run_one() {
  local controller=$1 scenario=$2 repeat=$3 index=$4
  local spec="$OUT/spec_${scenario}_${repeat}.json"
  local cfg="$OUT/config_${controller}.yaml"
  local dec="$OUT/decisions_${controller}_${scenario}_r${repeat}.csv"
  local ev="$OUT/events_${controller}_${scenario}_r${repeat}.csv"
  spec_for "$scenario" > "$spec"
  sed -e "s/^mode: shadow/mode: ${controller}/" \
      -e "s/^active_confirmation: false/active_confirmation: true/" \
      -e "s#^decisions_csv: .*#decisions_csv: ${dec}#" \
      -e "s#^events_csv: .*#events_csv: ${ev}#" \
      "$ROOT/controller/controller_config.yaml" | sed '1s/^\xEF\xBB\xBF//' > "$cfg"
  reset_pool
  local started
  started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  log "run $index start controller=$controller scenario=$scenario repeat=$repeat"
  sudo -u ubuntu nohup python3 "$ROOT/controller/controller.py" --config "$cfg" --duration 105 \
    > "$OUT/controller_${controller}_${scenario}_r${repeat}.log" 2>&1 &
  local pid=$!
  sleep 10
  local ids
  ids=$(sudo -u ubuntu python3 "$ROOT/experiments/phase3a_submit.py" --spec "$spec" --label "P3A ${controller} ${scenario} r${repeat}")
  log "run $index submitted $ids"
  for _ in $(seq 1 50); do
    pending=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
      http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
    [ "${pending:-1}" = "0" ] && break
    sleep 3
  done
  wait $pid 2>/dev/null
  local finished
  finished=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  echo "${index},${controller},${scenario},${repeat},${started},${finished},\"${ids//\"/}\"" >> "$OUT/runs.csv"
  log "run $index done $finished"
}

index=0
for scenario in duration_mix whisper_burst mixed; do
  for repeat in 1 2; do
    for controller in queue tara; do
      index=$((index+1))
      run_one "$controller" "$scenario" "$repeat" "$index"
    done
  done
done
reset_pool
log "all runs complete"
systemctl is-active correct-backend.service >> "$LOG"
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/ >> "$LOG"
grep MemAvailable /proc/meminfo >> "$LOG"
