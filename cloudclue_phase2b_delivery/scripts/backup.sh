#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT=/home/ubuntu/cloudclue
STAMP=$(date +%Y%m%d_%H%M%S)
DEST="$ROOT/backups/$STAMP"
mkdir -p "$DEST"
chmod 700 "$ROOT/backups" "$DEST"
sudo k3s kubectl get all,pvc,configmap,secret -n cloudclue -o yaml > "$DEST/kubernetes-cloudclue.yaml"
sudo k3s kubectl -n cloudclue exec statefulset/mysql -- sh -c 'mysqldump --single-transaction -uroot -p"$MYSQL_ROOT_PASSWORD" cloudclue' > "$DEST/cloudclue.sql"
cp -a "$ROOT/backend" "$ROOT/frontend" "$ROOT/deploy/k8s/overlays/vm132" "$DEST/"
if [[ -d "$ROOT/scripts" ]]; then cp -a "$ROOT/scripts" "$DEST/"; fi
if [[ -f "$ROOT/installation_manifest.json" ]]; then cp -a "$ROOT/installation_manifest.json" "$DEST/"; fi
if [[ -d "$ROOT/deploy/k8s/phase2a" ]]; then cp -a "$ROOT/deploy/k8s/phase2a" "$DEST/"; fi
if [[ -d "$ROOT/experiments/phase2a" ]]; then cp -a "$ROOT/experiments/phase2a" "$DEST/"; fi
if [[ -d "$ROOT/experiments/phase2b" ]]; then cp -a "$ROOT/experiments/phase2b" "$DEST/"; fi
for script in "$ROOT"/experiments/phase2b_*.py; do
  [[ -f "$script" ]] && cp -a "$script" "$DEST/"
done
if [[ -d "$ROOT/model-cache" ]]; then cp -a "$ROOT/model-cache" "$DEST/"; fi
tar -C "$ROOT/backups" -czf "$ROOT/backups/cloudclue-backup-$STAMP.tar.gz" "$STAMP"
chmod 600 "$DEST/cloudclue.sql" "$ROOT/backups/cloudclue-backup-$STAMP.tar.gz"
echo "Backup created: $ROOT/backups/cloudclue-backup-$STAMP.tar.gz"
