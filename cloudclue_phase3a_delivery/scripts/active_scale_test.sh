#!/bin/bash
# Active-mode functional test: real 1->2 ASR scale-up and 2->1 scale-down.
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3a
mkdir -p "$OUT"
rm -f "$OUT/controller_decisions_active.csv" "$OUT/scaling_events.csv" "$OUT/pod_timeline.csv"
echo "timestamp,pods,ready,replicas,ready_replicas" > "$OUT/pod_timeline.csv"

poll() {
  for _ in $(seq 1 70); do
    ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    read pods ready < <($K get pods -l app=asr-worker --no-headers 2>/dev/null | awk 'BEGIN{p=0;r=0}{p++; if ($2 ~ /^1\/1/) r++} END{print p, r}')
    reps=$($K get deployment asr-worker -o jsonpath='{.spec.replicas}')
    ready_reps=$($K get deployment asr-worker -o jsonpath='{.status.readyReplicas}')
    echo "$ts,${pods:-0},${ready:-0},${reps:-0},${ready_reps:-0}" >> "$OUT/pod_timeline.csv"
    sleep 4
  done
}

poll &
POLL_PID=$!

echo "== start active controller (tara, 285s) =="
sudo -u ubuntu nohup python3 "$ROOT/controller/controller.py" --config "$ROOT/controller/controller_config_active.yaml" \
  --duration 285 > "$OUT/controller_active.log" 2>&1 &
CTRL_PID=$!
sleep 12

echo "== submit real burst =="
sudo -u ubuntu python3 /tmp/burst.py --count 8 > "$OUT/burst_submission.json"
cat "$OUT/burst_submission.json"

wait $CTRL_PID
kill $POLL_PID 2>/dev/null
wait $POLL_PID 2>/dev/null

echo "== decisions =="
tail -n 40 "$OUT/controller_decisions_active.csv"
echo "== scaling events =="
cat "$OUT/scaling_events.csv" 2>/dev/null
echo "== pod timeline =="
cat "$OUT/pod_timeline.csv"
echo "== final pods =="
$K get pods -l app=asr-worker -o wide
echo "== protected service =="
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/
grep MemAvailable /proc/meminfo
