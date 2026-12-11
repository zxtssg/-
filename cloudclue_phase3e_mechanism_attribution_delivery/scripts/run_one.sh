#!/bin/bash
# Phase 3E: one run, parameterised by (method, trace, hpa scale-down window).
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3e
mkdir -p "$OUT/runs"
chown -R ubuntu:ubuntu "$OUT" 2>/dev/null || true

METHOD=$1        # HPA90-SINGLE | HPA90-DOUBLE | FQ90-DOUBLE
TRACE=$2
WINDOW=$3        # hpa scale-down stabilization seconds (HPA only)
TAG=$4

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$OUT/progress.log"; }
$K delete hpa asr-worker-hpa --ignore-not-found >/dev/null 2>&1
$K --request-timeout=20s scale deployment/asr-worker --replicas=1 >/dev/null 2>&1
for _ in $(seq 1 30); do
  ready=$($K get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null); [ "$ready" = "1" ] && break; sleep 2
done
for _ in $(seq 1 30); do
  q=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
      http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
  [ "${q:-1}" = "0" ] && break; sleep 2
done

if [ "${METHOD:0:3}" = "HPA" ]; then
  sed "s/stabilizationWindowSeconds: 120/stabilizationWindowSeconds: ${WINDOW}/" "$OUT/hpa_base.yaml" > "$OUT/runs/${TAG}_hpa.yaml"
  $K apply -f "$OUT/runs/${TAG}_hpa.yaml" >/dev/null 2>&1
  log "$TAG HPA applied window=${WINDOW}s"
  sleep 10
else
  sudo -u ubuntu nohup python3 "$ROOT/controller/controller.py" --config "$OUT/controller_fast_queue.yaml" --duration 330 \
    > "$OUT/runs/${TAG}_controller.log" 2>&1 &
  echo $! > "$OUT/runs/${TAG}_controller.pid"
  log "$TAG fast-queue started"
  sleep 8
fi

sudo -u ubuntu nohup python3 "$ROOT/experiments/phase3d_monitor2.py" --token-file "$ROOT/.runtime/operations.token" \
  --out "$OUT/runs/${TAG}_queue.csv" --duration 380 > /dev/null 2>&1 &
MON=$!
echo "timestamp,replicas,ready_replicas" > "$OUT/runs/${TAG}_replicas.csv"
(
  for _ in $(seq 1 95); do
    ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    rep=$($K get deploy asr-worker -o jsonpath='{.spec.replicas}' 2>/dev/null)
    rdy=$($K get deploy asr-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
    echo "$ts,${rep:-0},${rdy:-0}" >> "$OUT/runs/${TAG}_replicas.csv"
    sleep 4
  done
) &
REP=$!

SUBMIT_START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
log "$TAG submit start $SUBMIT_START"
sudo -u ubuntu python3 "$ROOT/experiments/phase3d_submit.py" --trace "$TRACE" \
  --out "$OUT/runs/${TAG}_arrivals.json" --tag "$TAG" > "$OUT/runs/${TAG}_submit.log" 2>&1
SUBMIT_END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
DRAINED=0
for _ in $(seq 1 60); do
  q=$(curl -s -m 5 -H "Authorization: Bearer $(cat $ROOT/.runtime/operations.token)" \
      http://10.43.36.183:8000/api/ops/queue 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(sum(v["pending"]+v["running"] for v in d["queues"].values()))' 2>/dev/null)
  [ "${q:-1}" = "0" ] && DRAINED=1 && break
  sleep 2
done
sleep 25
DRAIN_END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
kill -9 $MON $REP 2>/dev/null
if [ -f "$OUT/runs/${TAG}_controller.pid" ]; then kill -9 "$(cat "$OUT/runs/${TAG}_controller.pid")" 2>/dev/null; fi
pkill -9 -f "controller.py --config ${OUT}/controller_fast_queue.yaml" 2>/dev/null
if [ "${METHOD:0:3}" = "HPA" ]; then
  $K get hpa asr-worker-hpa -o yaml > "$OUT/runs/${TAG}_hpa_status.yaml" 2>&1
  $K describe hpa asr-worker-hpa > "$OUT/runs/${TAG}_hpa_describe.txt" 2>&1
  $K get events --field-selector involvedObject.kind=HorizontalPodAutoscaler > "$OUT/runs/${TAG}_hpa_events.txt" 2>&1
  $K delete hpa asr-worker-hpa --ignore-not-found >/dev/null 2>&1
fi
SUBMITTED=$(python3 -c "import json;d=json.load(open('$OUT/runs/${TAG}_arrivals.json'));print(sum(1 for t in d['tasks'] if t['task_id']))" 2>/dev/null)
echo "${TAG},${METHOD},${SUBMIT_START},${SUBMIT_END},${DRAIN_END},${SUBMITTED},${DRAINED}" >> "$OUT/run_windows.csv"
log "$TAG done drained=$DRAINED submitted=$SUBMITTED"
$K --request-timeout=20s scale deployment/asr-worker --replicas=1 >/dev/null 2>&1
