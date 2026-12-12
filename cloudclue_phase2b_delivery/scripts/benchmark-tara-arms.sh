#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
K='/usr/local/bin/k3s kubectl -n cloudclue'
OUT="$ROOT/experiments/phase2b/tara"
[[ ${EUID} -eq 0 ]] || { echo 'sudo required for K3s'; exit 2; }
[[ -f "$ROOT/backend/case_data/phase2b/catalog.json" ]] || { echo 'Corpus missing'; exit 2; }
if pgrep -f '[p]hase2b_workload.py' >/dev/null; then echo 'Formal workload still running'; exit 3; fi
if [[ -e "$OUT" ]]; then echo "Refusing to overwrite $OUT"; exit 3; fi
guard() {
  local available
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  (( available >= 2097152 )) || { echo "Memory floor breached: $available KiB"; exit 4; }
  systemctl is-active --quiet correct-backend.service
  [[ $(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/) == 200 ]]
  echo "MemAvailable=${available}KiB protected_http=200"
}
guard
[[ $($K get deployment asr-worker -o jsonpath='{.spec.replicas}') == 1 ]] || { echo 'Expected one ASR Worker'; exit 3; }
[[ $($K get deployment asr-worker -o jsonpath='{.spec.template.spec.containers[0].image}') == cloudclue-asr-worker:vm132-p2b-corpus ]] || { echo 'Corpus image not deployed'; exit 3; }
api_ip=$($K get svc api -o jsonpath='{.spec.clusterIP}')
metrics=$(curl -fsS --max-time 10 "http://$api_ip:8000/api/metrics")
for metric in analysis_pending_tasks analysis_running_tasks; do
  grep -q "^$metric 0$" <<< "$metrics" || { echo "Outstanding $metric"; exit 3; }
done
mkdir -p "$OUT"
$K patch deployment asr-worker --type=merge -p '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null}}}'
restore() {
  $K set resources deployment/asr-worker -c asr-worker --requests=cpu=500m,memory=384Mi --limits=cpu=1000m,memory=512Mi || true
  $K set env deployment/asr-worker WHISPER_CPU_THREADS=1 WORKER_CPU_LIMIT_MILLICORES=1000 WORKER_MEMORY_LIMIT_MIB=512 WORKER_REPLICA_COUNT=1 || true
  $K rollout status deployment/asr-worker --timeout=600s || true
  $K patch deployment asr-worker --type=merge -p '{"spec":{"strategy":{"type":"RollingUpdate","rollingUpdate":{"maxSurge":"25%","maxUnavailable":"25%"}}}}' || true
}
trap restore EXIT
for arm in A B C; do
  case "$arm" in
    A) cpu=500; memory=512; threads=1 ;;
    B) cpu=1000; memory=512; threads=1 ;;
    C) cpu=2000; memory=768; threads=2 ;;
  esac
  guard
  $K set resources deployment/asr-worker -c asr-worker --requests=cpu=500m,memory=384Mi --limits=cpu=${cpu}m,memory=${memory}Mi
  $K set env deployment/asr-worker WHISPER_CPU_THREADS=$threads WORKER_CPU_LIMIT_MILLICORES=$cpu WORKER_MEMORY_LIMIT_MIB=$memory WORKER_REPLICA_COUNT=1
  $K rollout status deployment/asr-worker --timeout=600s
  guard
  $K get pod -l app=asr-worker -o json > "$OUT/pod-$arm.json"
  grep MemAvailable /proc/meminfo > "$OUT/host-before-$arm.txt"
  grep -E '^(pswpin|pswpout) ' /proc/vmstat >> "$OUT/host-before-$arm.txt"
  $K exec deployment/asr-worker -- sh -c 'cat /sys/fs/cgroup/cpu.stat; cat /sys/fs/cgroup/memory.peak 2>/dev/null || cat /sys/fs/cgroup/memory/memory.max_usage_in_bytes 2>/dev/null || true' > "$OUT/cgroup-before-$arm.txt"
  python3 "$ROOT/experiments/phase2b_tara_collect.py" --api-url "http://$api_ip:8000" \
    --catalog "$ROOT/backend/case_data/phase2b/catalog.json" --arm "$arm" --out "$OUT/tasks-$arm.jsonl"
  $K exec deployment/asr-worker -- sh -c 'cat /sys/fs/cgroup/cpu.stat; cat /sys/fs/cgroup/memory.peak 2>/dev/null || cat /sys/fs/cgroup/memory/memory.max_usage_in_bytes 2>/dev/null || true' > "$OUT/cgroup-after-$arm.txt"
  grep MemAvailable /proc/meminfo > "$OUT/host-after-$arm.txt"
  grep -E '^(pswpin|pswpout) ' /proc/vmstat >> "$OUT/host-after-$arm.txt"
  guard
done
echo '[OK] Three sequential real ASR resource arms complete; restoring 1000m/512Mi/single-thread baseline.'
