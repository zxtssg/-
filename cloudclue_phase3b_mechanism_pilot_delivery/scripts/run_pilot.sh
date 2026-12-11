#!/bin/bash
# Phase 3B-Pilot: six real runs (A/B/C x two scenarios), randomised order.
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3b
mkdir -p "$OUT/runs"
chown -R ubuntu:ubuntu "$OUT" 2>/dev/null || true
: > "$OUT/progress.log"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$OUT/progress.log"; }

scenario_spec() {
  case "$1" in
    A) echo '{"asr":["speech-60s-v3","speech-60s-v4","speech-60s-v2","speech-60s-v1","speech-30s-v4","speech-30s-v3","speech-30s-v2","speech-30s-v1","speech-20s-v1","speech-20s-v2"]}' ;;
    B) echo '{"asr":["speech-05s-v1","speech-05s-v2","speech-05s-v3","speech-05s-v4","speech-05s-v1","speech-05s-v2","speech-05s-v3","speech-05s-v4","speech-05s-v1","speech-05s-v2","speech-05s-v3","speech-05s-v4"]}' ;;
  esac
}

reset_pool() {
  $K --request-timeout=20s scale deployment/asr-worker --replicas=1 >/dev/null 2>&1
  for _ in $(seq 1 40); do
    ready=$($K --request-timeout=10s get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
    [ "$ready" = "1" ] && return 0
    sleep 2
  done
  log "WARN reset timeout ready=$ready"
}

run_one() {
  local mode=$1 scenario=$2 repeat=$3 index=$4
  local tag="${scenario}_${mode}_r${repeat}"
  local spec="$OUT/runs/${tag}_spec.json"
  scenario_spec "$scenario" > "$spec"
  local cfg="$OUT/runs/${tag}_config.yaml"
  local up=2; [ "$mode" = "queue" ] || up=1
  sed -e "s/^mode: shadow/mode: ${mode}/" \
      -e "s/^active_confirmation: false/active_confirmation: true/" \
      -e "s/^  max_replicas: 3/  max_replicas: 2/" \
      -e "s/^  scale_up_consecutive: 2/  scale_up_consecutive: ${up}/" \
      -e "s#^decisions_csv: .*#decisions_csv: ${OUT}/runs/${tag}_decisions.csv#" \
      -e "s#^events_csv: .*#events_csv: ${OUT}/runs/${tag}_events.csv#" \
      "$ROOT/controller/controller_config.yaml" | sed '1s/^\xEF\xBB\xBF//' > "$cfg"
  reset_pool
  local started
  started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  log "run $index start $tag"
  sudo -u ubuntu nohup python3 "$ROOT/controller/controller.py" --config "$cfg" --duration 115 \
    > "$OUT/runs/${tag}_controller.log" 2>&1 &
  local pid=$!
  sleep 10
  local ids
  ids=$(sudo -u ubuntu python3 "$ROOT/experiments/phase3b_submit.py" --spec "$spec" --label "P3B ${tag}")
  log "run $index submitted $ids"
  for _ in $(seq 1 45); do
    pending=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
      http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
    [ "${pending:-1}" = "0" ] && break
    sleep 2
  done
  wait $pid 2>/dev/null
  local finished
  finished=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  echo "${index},${scenario},${mode},${repeat},${started},${finished},\"${ids//\"/}\"" >> "$OUT/experiment_manifest.csv"
  log "run $index done $finished"
}

log "pilot start"
echo "run_id,scenario,mode,repeat,started_at,finished_at,submitted" > "$OUT/experiment_manifest.csv"
run_one fast_queue B 1 1
run_one slo_aware A 1 2
run_one queue A 1 3
run_one slo_aware B 1 4
run_one fast_queue A 1 5
run_one queue B 1 6
reset_pool
log "pilot complete"
systemctl is-active correct-backend.service >> "$OUT/progress.log"
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/ >> "$OUT/progress.log"
grep MemAvailable /proc/meminfo >> "$OUT/progress.log"
