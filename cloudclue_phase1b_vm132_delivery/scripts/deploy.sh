#!/usr/bin/env bash
set -Eeuo pipefail

ROOT=/home/ubuntu/cloudclue
OVERLAY="$ROOT/deploy/k8s/overlays/vm132"
RUNTIME="$ROOT/.runtime"
SECRET_YAML="$RUNTIME/cloudclue-secret.yaml"
LOG="$ROOT/logs/deploy.log"
MODEL_CACHE="$ROOT/cache/huggingface/models--Systran--faster-whisper-tiny"
MODEL_REVISION=d90ca5fe260221311c53c58e660288d3deb8d356
MODEL_SHA256=dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1
K3S=/usr/local/bin/k3s

mkdir -p "$RUNTIME" "$ROOT/logs"
chmod 0700 "$RUNTIME"
exec > >(tee -a "$LOG") 2>&1

if [[ ${EUID} -ne 0 ]]; then
  echo '[STOP] Run with sudo; the K3s admin kubeconfig is root-only.'
  exit 1
fi
if ! systemctl is-active --quiet k3s; then echo '[STOP] K3s is not active.'; exit 2; fi
if ! systemctl is-active --quiet correct-backend.service; then echo '[STOP] Protected correct-backend.service is not active.'; exit 3; fi
health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
if [[ "$health" != 200 ]]; then echo "[STOP] Protected service health is HTTP $health."; exit 3; fi
check_memory() {
  local available
  local service_health
  available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  echo "MemAvailable=${available}KiB"
  if (( available < 2097152 )); then echo '[STOP] MemAvailable below 2GiB; no further workloads will be created.'; exit 3; fi
  if ! systemctl is-active --quiet correct-backend.service; then echo '[STOP] Protected correct-backend.service is not active.'; exit 3; fi
  service_health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
  if [[ "$service_health" != 200 ]]; then echo "[STOP] Protected service health is HTTP $service_health."; exit 3; fi
}
check_memory
node_status=$("$K3S" kubectl get nodes --request-timeout=10s)
if [[ "$node_status" != *' Ready '* ]]; then echo '[STOP] No Ready Kubernetes node.'; exit 3; fi
metrics_status=$("$K3S" kubectl get apiservice v1beta1.metrics.k8s.io)
if [[ "$metrics_status" != *'True'* ]]; then echo '[STOP] Metrics API is not available.'; exit 3; fi
if [[ ! -d "$MODEL_CACHE/snapshots/$MODEL_REVISION" ]]; then echo '[STOP] Pinned local Whisper model cache is missing.'; exit 3; fi
printf '%s  %s\n' "$MODEL_SHA256" "$MODEL_CACHE/snapshots/$MODEL_REVISION/model.bin" | sha256sum --check --status || { echo '[STOP] Pinned Whisper model hash mismatch.'; exit 3; }
images=$("$K3S" ctr -n k8s.io images list)
for image in cloudclue-backend:vm132-p1b cloudclue-asr-worker:vm132-p1b-fix1 cloudclue-frontend:vm132-p1b-fix1; do
  if [[ "$images" != *"$image"* ]]; then echo "[STOP] App image not imported: $image"; exit 3; fi
done
"$K3S" kubectl top nodes
"$K3S" kubectl top pods -A --containers

umask 077
for name in mysql-password mysql-root-password operations-token; do
  [[ -s "$RUNTIME/$name" ]] || openssl rand -hex 32 > "$RUNTIME/$name"
done
python3 - "$RUNTIME" "$SECRET_YAML" <<'PY'
import base64, pathlib, sys
r=pathlib.Path(sys.argv[1]); out=pathlib.Path(sys.argv[2])
pw=(r/'mysql-password').read_text().strip(); root=(r/'mysql-root-password').read_text().strip(); token=(r/'operations-token').read_text().strip()
values={'password':pw,'root-password':root,'operations-token':token,'database-url':f'mysql+pymysql://cloudclue:{pw}@mysql:3306/cloudclue?charset=utf8mb4'}
lines=['apiVersion: v1','kind: Secret','metadata:','  name: cloudclue-db','  namespace: cloudclue','type: Opaque','data:']
for k,v in values.items(): lines.append(f'  {k}: {base64.b64encode(v.encode()).decode()}')
out.write_text('\n'.join(lines)+'\n'); out.chmod(0o600)
PY
trap 'rm -f "$SECRET_YAML"' EXIT

echo '===== MySQL and database migration ====='
"$K3S" kubectl apply -f "$OVERLAY/namespace.yaml"
"$K3S" kubectl -n cloudclue apply -f "$SECRET_YAML"
"$K3S" kubectl -n cloudclue apply -f "$OVERLAY/quota.yaml" -f "$OVERLAY/configmap.yaml" -f "$OVERLAY/mysql.yaml"
"$K3S" kubectl -n cloudclue rollout status statefulset/mysql --timeout=240s
check_memory
"$K3S" kubectl -n cloudclue apply -f "$OVERLAY/migrate.yaml"
"$K3S" kubectl -n cloudclue wait --for=condition=complete job/cloudclue-migrate --timeout=180s
"$K3S" kubectl -n cloudclue logs job/cloudclue-migrate || true

echo '===== Seed pinned Whisper model cache PVC ====='
"$K3S" kubectl -n cloudclue apply -f "$OVERLAY/asr-model-cache.yaml"
"$K3S" kubectl -n cloudclue apply -f "$OVERLAY/model-cache-seed.yaml"
"$K3S" kubectl -n cloudclue wait --for=condition=complete job/model-cache-seed --timeout=240s
"$K3S" kubectl -n cloudclue logs job/model-cache-seed
"$K3S" kubectl -n cloudclue delete job/model-cache-seed --wait=true --timeout=60s
check_memory

echo '===== Deploy application services and single workers ====='
"$K3S" kubectl -n cloudclue apply -f "$OVERLAY/api.yaml" -f "$OVERLAY/stft-worker.yaml" -f "$OVERLAY/asr-worker.yaml" -f "$OVERLAY/frontend.yaml"
"$K3S" kubectl -n cloudclue rollout status deployment/api --timeout=180s
"$K3S" kubectl -n cloudclue rollout status deployment/frontend --timeout=180s
"$K3S" kubectl -n cloudclue rollout status deployment/stft-worker --timeout=180s
"$K3S" kubectl -n cloudclue rollout status deployment/asr-worker --timeout=600s

echo '===== Final resource and service checks ====='
"$K3S" kubectl -n cloudclue get pods,pvc,svc -o wide
"$K3S" kubectl top pods -A --containers
systemctl is-active correct-backend.service
health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
echo "correct_backend_http=$health"
if [[ "$health" != 200 ]]; then echo '[STOP] Protected service health failed.'; exit 4; fi
free -h
grep MemAvailable /proc/meminfo
check_memory
