#!/usr/bin/env bash
set -Eeuo pipefail

ROOT=/home/ubuntu/cloudclue
BUILDKITD="$ROOT/tools/buildkit-v0.35.1/buildkitd"
BUILDCTL="$ROOT/tools/buildkit-v0.35.1/buildctl"
SOCKET="$ROOT/.runtime/buildkitd.sock"
CONFIG="$ROOT/.runtime/buildkitd.toml"
LOG="$ROOT/logs/build-images.log"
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

target=${1:-all}
case "$target" in
  all)
    build_image cloudclue-backend:vm132-p1b "$ROOT/backend" Dockerfile "$CACHE/backend.tar"
    build_image cloudclue-asr-worker:vm132-p1b-fix1 "$ROOT/backend" Dockerfile.asr-worker "$CACHE/asr-worker-fix1.tar"
    build_image cloudclue-frontend:vm132-p1b-fix1 "$ROOT/frontend" Dockerfile "$CACHE/frontend-fix1.tar"
    ;;
  frontend)
    build_image cloudclue-frontend:vm132-p1b-fix1 "$ROOT/frontend" Dockerfile "$CACHE/frontend-fix1.tar"
    ;;
  asr-worker)
    build_image cloudclue-asr-worker:vm132-p1b-fix1 "$ROOT/backend" Dockerfile.asr-worker "$CACHE/asr-worker-fix1.tar"
    ;;
  *)
    echo "[ERROR] Unknown build target '$target'. Use 'all', 'frontend', or 'asr-worker'."
    exit 2
    ;;
esac

echo '===== Verifying imported application images ====='
images=$(/usr/local/bin/k3s ctr -n k8s.io images list)
for image in cloudclue-backend:vm132-p1b cloudclue-asr-worker:vm132-p1b-fix1 cloudclue-frontend:vm132-p1b-fix1; do
  if [[ "$images" != *"$image"* ]]; then
    echo "[ERROR] Expected image is missing from containerd: $image"
    exit 1
  fi
done
printf '%s\n' "$images" | grep 'cloudclue-'
echo '[OK] All three app images are present in the K3s containerd namespace.'
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_backend_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/
free -h
grep MemAvailable /proc/meminfo
