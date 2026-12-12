#!/usr/bin/env bash
set -Eeuo pipefail

ROOT=/home/ubuntu/cloudclue
K3S=/usr/local/bin/k3s
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
LOG="$ROOT/logs/asr-diagnosis-$STAMP.txt"
mkdir -p "$ROOT/logs"
exec > >(tee "$LOG") 2>&1

if [[ ${EUID} -ne 0 ]]; then
  echo '[ERROR] Run with sudo; the K3s admin kubeconfig is root-only.'
  exit 1
fi

echo '===== Host resources and protected service ====='
date -Is
free -h
grep '^MemAvailable:' /proc/meminfo
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_backend_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/

echo '===== CloudClue resources ====='
"$K3S" kubectl -n cloudclue get pods,deployments,statefulsets,jobs,pvc,svc -o wide || true
"$K3S" kubectl top nodes || true
"$K3S" kubectl top pods -A --containers || true

echo '===== ASR Deployment ====='
"$K3S" kubectl -n cloudclue describe deployment/asr-worker || true
for pod in $("$K3S" kubectl -n cloudclue get pods -l app=asr-worker -o name 2>/dev/null); do
  echo "===== Describe $pod ====="
  "$K3S" kubectl -n cloudclue describe "$pod" || true
  echo "===== Current logs $pod ====="
  "$K3S" kubectl -n cloudclue logs "$pod" --all-containers=true --tail=250 || true
  echo "===== Previous logs $pod ====="
  "$K3S" kubectl -n cloudclue logs "$pod" --all-containers=true --previous --tail=250 || true
done

echo '===== Namespace events ====='
"$K3S" kubectl -n cloudclue get events --sort-by=.lastTimestamp | tail -n 100 || true
echo "[OK] Read-only diagnosis saved to $LOG"
