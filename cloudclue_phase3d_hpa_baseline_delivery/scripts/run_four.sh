#!/bin/bash
# Phase 3D: four single runs (FIXED-1, FIXED-2, HPA, FAST-QUEUE) on one frozen 240 s trace.
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3d
mkdir -p "$OUT/runs"
chown -R ubuntu:ubuntu "$OUT" 2>/dev/null || true
: > "$OUT/progress.log"
: > "$OUT/run_windows.csv"
echo "run_id,method,submit_start,submit_end,drain_end,submitted" >> "$OUT/run_windows.csv"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$OUT/progress.log"; }

reset() {
  $K delete hpa asr-worker-hpa --ignore-not-found >/dev/null 2>&1
  $K --request-timeout=20s scale deployment/asr-worker --replicas="$1" >/dev/null 2>&1
  for _ in $(seq 1 30); do
    ready=$($K get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
    [ "$ready" = "$1" ] && return 0
    sleep 2
  done
  log "WARN reset wanted=$1 ready=$ready"
}

poll_replicas() {
  local out=$1
  echo "timestamp,replicas,ready_replicas" > "$out"
  for _ in $(seq 1 80); do
    ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    rep=$($K get deploy asr-worker -o jsonpath='{.spec.replicas}' 2>/dev/null)
    rdy=$($K get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
    echo "$ts,${rep:-0},${rdy:-0}" >> "$out"
    sleep 4
  done
}

run_one() {
  local method=$1 index=$2 replicas=$3
  local tag="run${index}_${method}"
  reset "$replicas"
  if [ "$method" = "HPA" ]; then
    $K apply -f "$OUT/hpa.yaml" >/dev/null 2>&1
    log "run $index HPA applied"
    sleep 8
  fi
  local mon="$OUT/runs/${tag}_queue.csv"
  local rep="$OUT/runs/${tag}_replicas.csv"
  sudo -u ubuntu nohup python3 "$ROOT/experiments/phase3d_monitor.py" --token-file "$ROOT/.runtime/operations.token" \
    --out "$mon" --duration 360 > /dev/null 2>&1 &
  local monpid=$!
  poll_replicas "$rep" &
  local reppid=$!
  sleep 1
  local submit_start; submit_start=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  log "run $index start $tag"
  if [ "$method" = "FAST-QUEUE" ]; then
    local cfg="$OUT/runs/${tag}_config.yaml"
    sed -e "s/^mode: shadow/mode: fast_queue/" \
        -e "s/^active_confirmation: false/active_confirmation: true/" \
        -e "s/^  max_replicas: 3/  max_replicas: 2/" \
        -e "s/^  scale_up_consecutive: 2/  scale_up_consecutive: 1/" \
        -e "s#^decisions_csv: .*#decisions_csv: ${OUT}/runs/${tag}_decisions.csv#" \
        -e "s#^events_csv: .*#events_csv: ${OUT}/runs/${tag}_events.csv#" \
        "$ROOT/controller/controller_config.yaml" | sed '1s/^\xEF\xBB\xBF//' > "$cfg"
    sudo -u ubuntu nohup python3 "$ROOT/controller/controller.py" --config "$cfg" --duration 330 \
      > "$OUT/runs/${tag}_controller.log" 2>&1 &
    echo $! > "$OUT/runs/${tag}_controller.pid"
  fi
  sudo -u ubuntu python3 "$ROOT/experiments/phase3d_submit.py" --trace "$OUT/traces/dynamic_240s.json" \
    --out "$OUT/runs/${tag}_arrivals.json" --tag "$tag" > "$OUT/runs/${tag}_submit.log" 2>&1
  local submit_end; submit_end=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  local drained=0
  for _ in $(seq 1 60); do
    q=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
        http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
    if [ "${q:-1}" = "0" ]; then drained=1; break; fi
    sleep 2
  done
  sleep 20   # observe post-load replica behaviour for 20 s
  local drain_end; drain_end=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  kill -9 $monpid 2>/dev/null
  kill -9 $reppid 2>/dev/null
  pkill -9 -f "phase3d_monitor.py .*${tag}_queue.csv" 2>/dev/null
  if [ -f "$OUT/runs/${tag}_controller.pid" ]; then
    kill -9 "$(cat "$OUT/runs/${tag}_controller.pid")" 2>/dev/null
    pkill -9 -f "controller.py --config ${OUT}/runs/${tag}_config.yaml" 2>/dev/null
  fi
  if [ "$method" = "HPA" ]; then
    $K get hpa asr-worker-hpa -o yaml > "$OUT/runs/${tag}_hpa.yaml" 2>&1
    $K describe hpa asr-worker-hpa > "$OUT/runs/${tag}_hpa_describe.txt" 2>&1
    $K get events --field-selector involvedObject.name=asr-worker-hpa -o wide > "$OUT/runs/${tag}_hpa_events.txt" 2>&1
    $K get events --field-selector involvedObject.kind=HorizontalPodAutoscaler > "$OUT/runs/${tag}_hpa_events2.txt" 2>&1
    $K delete hpa asr-worker-hpa --ignore-not-found >/dev/null 2>&1
  fi
  local submitted
  submitted=$(python3 -c "import json;d=json.load(open('$OUT/runs/${tag}_arrivals.json'));print(sum(1 for t in d['tasks'] if t['task_id']))" 2>/dev/null)
  echo "${index},${method},${submit_start},${submit_end},${drain_end},${submitted}" >> "$OUT/run_windows.csv"
  log "run $index done drained=$drained submitted=$submitted"
}

run_one FIXED-1 1 1
run_one FIXED-2 2 2
run_one HPA 3 1
run_one FAST-QUEUE 4 1
reset 1
log "phase3d complete"
systemctl is-active correct-backend.service >> "$OUT/progress.log"
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/ >> "$OUT/progress.log"
grep MemAvailable /proc/meminfo >> "$OUT/progress.log"
