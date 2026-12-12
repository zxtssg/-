#!/bin/bash
# Phase 3C: six fixed-replica capacity runs (1 or 2 ASR workers, 3 arrival rates).
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3c
mkdir -p "$OUT/runs"
chown -R ubuntu:ubuntu "$OUT" 2>/dev/null || true
: > "$OUT/progress.log"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$OUT/progress.log"; }
: > "$OUT/run_windows.csv"
echo "run_id,replicas,rate,submit_start,submit_end,drain_end,submitted" >> "$OUT/run_windows.csv"

set_replicas() {
  $K --request-timeout=20s scale deployment/asr-worker --replicas="$1" >/dev/null 2>&1
  for _ in $(seq 1 60); do
    ready=$($K --request-timeout=10s get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
    [ "$ready" = "$1" ] && return 0
    sleep 2
  done
  log "WARN replicas timeout wanted=$1 ready=$ready"
}

run_one() {
  local replicas=$1 rate=$2 index=$3
  local tag="rep${replicas}_rate${rate}"
  set_replicas "$replicas"
  # wait for an empty queue before starting
  for _ in $(seq 1 60); do
    q=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
        http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
    [ "${q:-1}" = "0" ] && break
    sleep 2
  done
  log "run $index start $tag"
  sudo -u ubuntu nohup python3 "$ROOT/experiments/phase3c_monitor.py" \
    --token-file "$ROOT/.runtime/operations.token" --out "$OUT/runs/${tag}_queue.csv" --duration 320 \
    > "$OUT/runs/${tag}_monitor.log" 2>&1 &
  local mon=$!
  sleep 1
  local submit_start
  submit_start=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  sudo -u ubuntu python3 "$ROOT/experiments/phase3c_submit.py" \
    --trace "$OUT/traces/rate_${rate}.json" --out "$OUT/runs/${tag}_arrivals.json" --tag "$tag" \
    > "$OUT/runs/${tag}_submit.log" 2>&1
  local submit_end
  submit_end=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  # drain: empty queue with a hard timeout of 180 s
  local drained=0
  for _ in $(seq 1 90); do
    q=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
        http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
    if [ "${q:-1}" = "0" ]; then drained=1; break; fi
    sleep 2
  done
  local drain_end
  drain_end=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  kill $mon 2>/dev/null
  wait $mon 2>/dev/null
  local submitted
  submitted=$(python3 -c "import json;d=json.load(open('$OUT/runs/${tag}_arrivals.json'));print(sum(1 for t in d['tasks'] if t['task_id']))" 2>/dev/null)
  echo "${index},${replicas},${rate},${submit_start},${submit_end},${drain_end},${submitted}" >> "$OUT/run_windows.csv"
  log "run $index done drained=$drained submitted=$submitted"
}

run_one 1 0.2 1
run_one 1 0.4 2
run_one 1 0.6 3
run_one 2 0.2 4
run_one 2 0.4 5
run_one 2 0.6 6
set_replicas 1
log "capacity runs complete"
systemctl is-active correct-backend.service >> "$OUT/progress.log"
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/ >> "$OUT/progress.log"
grep MemAvailable /proc/meminfo >> "$OUT/progress.log"
