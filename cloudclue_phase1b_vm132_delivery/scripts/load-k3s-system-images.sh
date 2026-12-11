#!/usr/bin/env bash
set -Eeuo pipefail

ARCHIVE=/home/ubuntu/cloudclue/cache/k3s-airgap-images-amd64.tar.zst
DEST_DIR=/var/lib/rancher/k3s/agent/images
EXPECTED_SHA256=0dc2fb9892e27f19c72ef640310afa20ee418b653a0049b44dce21bafbd8a308

if [[ ${EUID} -ne 0 ]]; then
  echo '[ERROR] Run this script with sudo.' >&2
  exit 1
fi
if [[ ! -s "$ARCHIVE" ]]; then
  echo "[ERROR] Official K3s image archive not found: $ARCHIVE" >&2
  exit 1
fi
printf '%s  %s\n' "$EXPECTED_SHA256" "$ARCHIVE" | sha256sum --check --status || {
  echo '[ERROR] K3s air-gap archive SHA256 mismatch; refusing to import.' >&2
  exit 1
}
if ! systemctl is-active --quiet k3s; then
  echo '[ERROR] K3s is not active; refusing to change its image store.' >&2
  exit 1
fi
if ! systemctl is-active --quiet correct-backend.service; then
  echo '[ERROR] Original correct-backend.service is not active; stopping.' >&2
  exit 1
fi
http_code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
if [[ "$http_code" != 200 ]]; then
  echo "[ERROR] Original service health check returned HTTP $http_code; stopping." >&2
  exit 1
fi
mem_available_kib=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
if (( mem_available_kib < 2097152 )); then
  echo "[ERROR] MemAvailable ${mem_available_kib} KiB is below the 2 GiB safety floor." >&2
  exit 1
fi
mkdir -p "$DEST_DIR"
install -o root -g root -m 0644 "$ARCHIVE" "$DEST_DIR/k3s-airgap-images-amd64.tar.zst"
echo '[OK] Verified official K3s v1.37.3+k3s1 air-gap archive placed in the running K3s image-import directory.'
echo '[INFO] K3s imports the archive without restarting the service. Wait briefly, then run:'
echo '       sudo /home/ubuntu/cloudclue/scripts/postinstall-audit.sh'
echo '[INFO] No CloudClue workload has been created.'
