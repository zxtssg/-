#!/usr/bin/env bash
set -euo pipefail
ROOT=/home/ubuntu/cloudclue
MODE=${1:---dry-run}

echo "Mode: $MODE"
echo 'This script does not uninstall anything by default.'
echo 'Required preconditions: answer backups verified; confirm K3s was installed for CloudClue and no other namespace/workload depends on it.'
if ! systemctl is-active --quiet k3s; then echo 'K3s is not active; nothing to remove.'; exit 0; fi
sudo k3s kubectl get namespaces
sudo k3s kubectl get pods -A -o wide
if [[ "$MODE" == '--dry-run' ]]; then
  echo 'DRY RUN only: planned project cleanup is namespace cloudclue (including Prometheus PVC, exporters, Services and Phase2B corpus images) and project files under /home/ubuntu/cloudclue after verified backup of database, scripts, selected audio, raw experiments, models and reports.'
  echo 'K3s removal is intentionally excluded unless an administrator separately confirms exclusive ownership.'
  exit 0
fi
if [[ "$MODE" != '--execute' || "${CONFIRM_K3S_EXCLUSIVE:-}" != 'vm-132-cloudclue' ]]; then
  echo 'Refusing: use --execute and explicitly set CONFIRM_K3S_EXCLUSIVE=vm-132-cloudclue only after confirming no dependent workloads.' >&2; exit 3
fi
shopt -s nullglob
backups=("$ROOT/backups"/cloudclue-backup-*.tar.gz)
if (( ${#backups[@]} == 0 )); then echo 'Refusing: no project backup archive found.' >&2; exit 3; fi
echo 'Refusing automated K3s uninstall: review namespaces and the official uninstall procedure manually after defense.' >&2
exit 4
