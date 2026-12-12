#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/ubuntu/cloudclue
[[ ${EUID} -eq 0 ]] || { echo '[STOP] sudo is required for the root-only K3s kubeconfig.'; exit 2; }
if pgrep -f '[p]hase2b_workload.py' >/dev/null; then
  echo '[STOP] Formal workload still running.'
  exit 3
fi
mkdir -p "$ROOT/logs"
exec > >(tee -a "$ROOT/logs/phase2b-finish.log") 2>&1
echo "===== Phase 2B protected finish $(date -Is) ====="
bash "$ROOT/scripts/export-phase2b-tasks.sh"
bash "$ROOT/scripts/deploy-tara-corpus.sh"
bash "$ROOT/scripts/benchmark-tara-arms.sh"
echo "===== Phase 2B root steps completed $(date -Is) ====="
