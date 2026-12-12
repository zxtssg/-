#!/usr/bin/env bash
set -Eeuo pipefail

ROOT=/home/ubuntu/cloudclue
BUILDKITD="$ROOT/tools/buildkit-v0.35.1/buildkitd"
BUILDCTL="$ROOT/tools/buildkit-v0.35.1/buildctl"
SOCKET="$ROOT/.runtime/buildkitd.sock"
CONFIG="$ROOT/.runtime/buildkitd.toml"
LOG="$ROOT/logs/phase2b-corpus-build-images.log"
CACHE="$ROOT/cache/images"
DAEMON_PID=''
mkdir -p "$ROOT/.runtime" "$ROOT/logs" "$CACHE"
exec > >(tee -a "$LOG") 2>&1

cleanup() {
  if [[ -n "$DAEMON_PID" ]] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    kill "$DAEMON_PID" || true
    wait "$DAEMON_PID" || true
  fi
  rm -f "$SOCKET"
}
trap cleanup EXIT

if [[ ${EUID} -ne 0 ]]; then
  echo '[ERROR] Run with sudo so BuildKit can use the K3s containerd socket.'
  exit 1
fi
if ! systemctl is-active --quiet k3s || ! systemctl is-active --quiet correct-backend.service; then
  echo '[ERROR] K3s or the protected correct-backend service is not active.'
  exit 1
fi
health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
if [[ "$health" != 200 ]]; then
  echo "[ERROR] Protected service health is HTTP $health."
  exit 1
fi
if [[ ! -x "$BUILDKITD" || ! -x "$BUILDCTL" ]]; then
  echo '[ERROR] Verified project-local BuildKit v0.35.1 binaries are missing.'
  exit 1
fi
if [[ ! -S /run/k3s/containerd/containerd.sock ]]; then
  echo '[ERROR] K3s containerd socket is missing.'
  exit 1
fi

check_memory() {
  local available
  local service_health
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  echo "MemAvailable=${available}KiB"
  if (( available < 2097152 )); then
    echo '[ERROR] MemAvailable fell below the 2 GiB safety floor; stopping.'
    exit 1
  fi
  if ! systemctl is-active --quiet correct-backend.service; then
    echo '[ERROR] Protected correct-backend.service is not active; stopping.'
    exit 1
  fi
  service_health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
  if [[ "$service_health" != 200 ]]; then
    echo "[ERROR] Protected service health is HTTP $service_health; stopping."
    exit 1
  fi
}
check_memory

cat > "$CONFIG" <<EOF
root = "$ROOT/cache/buildkit-state"
[worker.oci]
enabled = false
[worker.containerd]
enabled = true
address = "/run/k3s/containerd/containerd.sock"
namespace = "cloudclue-buildkit"
snapshotter = "overlayfs"
gc = true
reservedSpace = "1GB"
maxUsedSpace = "10GB"
minFreeSpace = "20GB"
max-parallelism = 1
EOF
chmod 0600 "$CONFIG"

echo '===== Starting temporary, project-scoped BuildKit v0.35.1 ====='
"$BUILDKITD" \
  --config "$CONFIG" \
  --addr "unix://$SOCKET" \
  --containerd-worker=true \
  --containerd-worker-addr=/run/k3s/containerd/containerd.sock \
  --containerd-worker-net=host \
  --containerd-max-parallelism=1 \
  --oci-worker=false > "$ROOT/logs/buildkitd.log" 2>&1 &
DAEMON_PID=$!
ready=0
for _ in $(seq 1 30); do
  if "$BUILDCTL" --addr "unix://$SOCKET" debug workers >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if (( ready == 0 )); then
  cat "$ROOT/logs/buildkitd.log"
  echo '[ERROR] Temporary BuildKit daemon failed readiness.'
  exit 1
fi
"$BUILDCTL" --addr "unix://$SOCKET" debug workers

build_image() {
  local tag="$1" context="$2" dockerfile="$3" archive="$4"
  echo "===== Building $tag ====="
  check_memory
  "$BUILDCTL" --addr "unix://$SOCKET" build \
    --progress plain \
    --frontend dockerfile.v0 \
    --local "context=$context" \
    --local "dockerfile=$context" \
    --opt "filename=$dockerfile" \
    --output "type=docker,name=docker.io/library/$tag,dest=$archive"
  check_memory
  echo "===== Importing $archive into K3s namespace k8s.io ====="
  /usr/local/bin/k3s ctr -n k8s.io images import "$archive"
}

build_image cloudclue-backend:vm132-p2b-corpus "$ROOT/backend" Dockerfile "$CACHE/backend-p2b-corpus.tar"

build_image cloudclue-asr-worker:vm132-p2b-corpus "$ROOT/backend" Dockerfile.asr-worker "$CACHE/asr-worker-p2b-corpus.tar"

echo '===== Verifying imported application images ====='
images=$(/usr/local/bin/k3s ctr -n k8s.io images list)
for image in cloudclue-backend:vm132-p2b-corpus cloudclue-asr-worker:vm132-p2b-corpus; do
  if [[ "$images" != *"$image"* ]]; then
    echo "[ERROR] Expected image is missing from containerd: $image"
    exit 1
  fi
done
printf '%s\n' "$images" | grep 'cloudclue-'
echo '[OK] Phase2B backend image are present in the K3s containerd namespace.'
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_backend_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/
free -h
grep MemAvailable /proc/meminfo


