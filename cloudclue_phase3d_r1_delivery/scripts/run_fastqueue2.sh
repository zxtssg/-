#!/bin/bash
# Phase 3D-R1: one valid FAST-QUEUE round on the frozen 240 s trace.
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3d
TAG=run5_FAST-QUEUE2
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$OUT/progress_r1.log"; }
: > "$OUT/progress_r1.log"

$K delete hpa asr-worker-hpa --ignore-not-found >/dev/null 2>&1
$K --request-timeout=20s scale deployment/asr-worker --replicas=1 >/dev/null 2>&1
for _ in $(seq 1 30); do
  ready=$($K get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
  [ "$ready" = "1" ] && break
  sleep 2
done
for _ in $(seq 1 30); do
  q=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
      http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
  [ "${q:-1}" = "0" ] && break
  sleep 2
done

sudo -u ubuntu nohup python3 "$ROOT/experiments/phase3d_monitor2.py" --token-file "$ROOT/.runtime/operations.token" \
  --out "$OUT/runs2/${TAG}_queue.csv" --duration 360 > /dev/null 2>&1 &
MON=$!
echo "timestamp,replicas,ready_replicas" > "$OUT/runs2/${TAG}_replicas.csv"
(
  for _ in $(seq 1 85); do
    ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    rep=$($K get deploy asr-worker -o jsonpath='{.spec.replicas}' 2>/dev/null)
    rdy=$($K get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
    echo "$ts,${rep:-0},${rdy:-0}" >> "$OUT/runs2/${TAG}_replicas.csv"
    sleep 4
  done
) &
REP=$!

sudo -u ubuntu nohup python3 "$ROOT/controller/controller.py" --config "$OUT/controller_fast_queue.yaml" --duration 330 \
  > "$OUT/runs2/${TAG}_controller.log" 2>&1 &
CTRL=$!
log "controller started $CTRL"
sleep 8
SUBMIT_START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
sudo -u ubuntu python3 "$ROOT/experiments/phase3d_submit.py" --trace "$OUT/traces/dynamic_240s.json" \
  --out "$OUT/runs2/${TAG}_arrivals.json" --tag "$TAG" > "$OUT/runs2/${TAG}_submit.log" 2>&1
SUBMIT_END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
log "submit done $SUBMIT_START -> $SUBMIT_END"

drained=0
for _ in $(seq 1 60); do
  q=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
      http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
  if [ "${q:-1}" = "0" ]; then drained=1; break; fi
  sleep 2
done
sleep 25
DRAIN_END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
kill -9 $MON $REP 2>/dev/null
kill -9 $CTRL 2>/dev/null
pkill -9 -f "controller.py --config ${OUT}/controller_fast_queue.yaml" 2>/dev/null
SUBMITTED=$(python3 -c "import json;d=json.load(open('$OUT/runs2/${TAG}_arrivals.json'));print(sum(1 for t in d['tasks'] if t['task_id']))" 2>/dev/null)
echo "5,FAST-QUEUE-VALID,${SUBMIT_START},${SUBMIT_END},${DRAIN_END},${SUBMITTED}" >> "$OUT/run_windows_r1.csv"
log "done drained=$drained submitted=$SUBMITTED"
$K --request-timeout=20s scale deployment/asr-worker --replicas=1 >/dev/null 2>&1
systemctl is-active correct-backend.service >> "$OUT/progress_r1.log"
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/ >> "$OUT/progress_r1.log"
grep MemAvailable /proc/meminfo >> "$OUT/progress_r1.log"
