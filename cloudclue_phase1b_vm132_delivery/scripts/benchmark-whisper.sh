#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
K3S=/usr/local/bin/k3s
LOG="$ROOT/logs/whisper-benchmark.log"
mkdir -p "$ROOT/logs"
exec > >(tee -a "$LOG") 2>&1
if [[ ${EUID} -ne 0 ]]; then echo '[STOP] Run with sudo.'; exit 1; fi
CURRENT_JOB=''
cleanup() {
  if [[ -n "$CURRENT_JOB" ]]; then
    "$K3S" kubectl -n cloudclue delete "job/$CURRENT_JOB" --ignore-not-found=true --wait=true --timeout=120s || true
  fi
}
trap cleanup EXIT

check_host() {
  local available health
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  echo "MemAvailable=${available}KiB"
  if (( available < 2097152 )); then echo '[STOP] Available memory below 2 GiB.'; exit 2; fi
  if ! systemctl is-active --quiet correct-backend.service; then echo '[STOP] Protected service inactive.'; exit 2; fi
  health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
  if [[ "$health" != 200 ]]; then echo "[STOP] Protected service HTTP $health."; exit 2; fi
}

if [[ $(find "$ROOT/test-data/phase1a-20" -maxdepth 1 -name 'speech-*.wav' -type f | wc -l) -ne 20 ]]; then
  echo '[STOP] Existing Phase 1A corpus must contain exactly 20 WAVs.'; exit 2
fi
mkdir -p "$ROOT/experiments/results"
check_host
for arm in A B C; do
  case "$arm" in
    A) cpu=500m; memory=512Mi; cpu_request=250m; memory_request=384Mi; threads=1 ;;
    B) cpu=1000m; memory=512Mi; cpu_request=500m; memory_request=384Mi; threads=1 ;;
    C) cpu=2000m; memory=768Mi; cpu_request=1000m; memory_request=512Mi; threads=2 ;;
  esac
  lower=$(printf '%s' "$arm" | tr 'A-Z' 'a-z')
  job="whisper-bench-$lower"
  if "$K3S" kubectl -n cloudclue get job "$job" >/dev/null 2>&1; then
    echo "[STOP] Job $job already exists; inspect it before rerunning."; exit 2
  fi
  check_host
  echo "===== Arm $arm: limit $cpu CPU, $memory RAM, $threads thread(s) ====="
  cat <<YAML | "$K3S" kubectl -n cloudclue apply -f -
apiVersion: batch/v1
kind: Job
metadata:
  name: $job
  namespace: cloudclue
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: benchmark
          image: cloudclue-asr-worker:vm132-p1b-fix1
          imagePullPolicy: IfNotPresent
          command: [python, -u, /benchmark/vm132_whisper_benchmark.py]
          args: [--arm, $arm, --output, /results/whisper-arm-$lower.csv]
          env:
            - {name: WHISPER_CACHE_DIR, value: /model-cache}
            - {name: HF_HUB_OFFLINE, value: "1"}
            - {name: WHISPER_REVISION, value: d90ca5fe260221311c53c58e660288d3deb8d356}
            - {name: WHISPER_DEVICE, value: cpu}
            - {name: WHISPER_COMPUTE_TYPE, value: int8}
            - {name: WHISPER_CPU_THREADS, value: "$threads"}
            - {name: PYTHONPATH, value: /app}
            - {name: OPENBLAS_NUM_THREADS, value: "1"}
            - {name: OMP_NUM_THREADS, value: "1"}
          resources:
            requests: {cpu: $cpu_request, memory: $memory_request}
            limits: {cpu: $cpu, memory: $memory}
          volumeMounts:
            - {name: model-cache, mountPath: /model-cache, readOnly: true}
            - {name: corpus, mountPath: /corpus, readOnly: true}
            - {name: benchmark-script, mountPath: /benchmark, readOnly: true}
            - {name: results, mountPath: /results}
      volumes:
        - name: model-cache
          persistentVolumeClaim: {claimName: asr-model-cache}
        - name: corpus
          hostPath: {path: $ROOT/test-data/phase1a-20, type: Directory}
        - name: benchmark-script
          hostPath: {path: $ROOT/experiments, type: Directory}
        - name: results
          hostPath: {path: $ROOT/experiments/results, type: Directory}
YAML
  CURRENT_JOB="$job"
  completed=0
  for _ in $(seq 1 120); do
    succeeded=$("$K3S" kubectl -n cloudclue get "job/$job" -o jsonpath='{.status.succeeded}')
    failed=$("$K3S" kubectl -n cloudclue get "job/$job" -o jsonpath='{.status.failed}')
    if [[ "${succeeded:-0}" -gt 0 ]]; then completed=1; break; fi
    if [[ "${failed:-0}" -gt 0 ]]; then break; fi
    sleep 10
    check_host
  done
  if (( completed == 0 )); then
    "$K3S" kubectl -n cloudclue get pods -l job-name="$job" -o wide || true
    "$K3S" kubectl -n cloudclue logs "job/$job" --tail=100 || true
    "$K3S" kubectl -n cloudclue get events --sort-by=.lastTimestamp | tail -n 30 || true
    exit 3
  fi
  "$K3S" kubectl -n cloudclue logs "job/$job"
  "$K3S" kubectl -n cloudclue delete "job/$job" --wait=true --timeout=120s
  CURRENT_JOB=''
  check_host
  "$K3S" kubectl top nodes || true
done
echo '[OK] All three Whisper arms completed; CSV results are under /home/ubuntu/cloudclue/experiments/results.'
