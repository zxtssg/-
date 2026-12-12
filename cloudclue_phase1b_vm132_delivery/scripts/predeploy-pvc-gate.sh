#!/usr/bin/env bash
set -Eeuo pipefail

K3S=/usr/local/bin/k3s
NS=cloudclue-preflight
LOG=/home/ubuntu/cloudclue/logs/predeploy-pvc-gate.log
CREATED_NS=0
PV_NAME=''
mkdir -p "$(dirname "$LOG")"
exec > >(tee -a "$LOG") 2>&1

cleanup() {
  if (( CREATED_NS == 1 )); then
    if ! "$K3S" kubectl delete namespace "$NS" --wait=true --timeout=120s; then
      echo "[ERROR] Failed to clean up temporary namespace $NS."
      exit 1
    fi
  fi
  if [[ -n "$PV_NAME" ]]; then
    for _ in $(seq 1 30); do
      if ! "$K3S" kubectl get pv "$PV_NAME" >/dev/null 2>&1; then
        echo "[OK] Temporary PV $PV_NAME was deleted with its PVC."
        return
      fi
      sleep 2
    done
    echo "[WARN] Temporary PV $PV_NAME still exists after namespace cleanup; inspect it before proceeding."
    exit 1
  fi
}
trap cleanup EXIT

if [[ ${EUID} -ne 0 ]]; then
  echo '[ERROR] Run with sudo.'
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
available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
if (( available < 2097152 )); then
  echo "[ERROR] MemAvailable ${available} KiB is below the 2 GiB floor."
  exit 1
fi
if "$K3S" kubectl get namespace "$NS" >/dev/null 2>&1; then
  echo "[ERROR] Namespace $NS already exists; refusing to touch it."
  exit 1
fi
image_inventory=$("$K3S" ctr -n k8s.io images list)
if [[ "$image_inventory" != *'docker.io/rancher/mirrored-pause:3.10.2'* ]]; then
  echo '[ERROR] Expected pause image is not available in containerd namespace k8s.io.'
  exit 1
fi

echo '===== Pre-deploy resource snapshot ====='
date -Is
free -h
"$K3S" kubectl top nodes
"$K3S" kubectl top pods -A --containers
"$K3S" kubectl get nodes
"$K3S" kubectl get storageclass
"$K3S" kubectl get pvc -A

echo '===== Isolated Local Path PVC smoke test ====='
"$K3S" kubectl create namespace "$NS"
CREATED_NS=1
cat <<'YAML' | "$K3S" kubectl apply -f -
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: local-path-smoke
  namespace: cloudclue-preflight
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: local-path
  resources:
    requests:
      storage: 1Mi
---
apiVersion: v1
kind: Pod
metadata:
  name: local-path-smoke
  namespace: cloudclue-preflight
spec:
  restartPolicy: Never
  containers:
    - name: pause
      image: docker.io/rancher/mirrored-pause:3.10.2
      imagePullPolicy: IfNotPresent
      resources:
        requests: {cpu: 10m, memory: 16Mi}
        limits: {cpu: 100m, memory: 32Mi}
      volumeMounts:
        - name: data
          mountPath: /smoke
  volumes:
    - name: data
      persistentVolumeClaim:
        claimName: local-path-smoke
YAML

if ! "$K3S" kubectl wait --for=condition=Ready pod/local-path-smoke -n "$NS" --timeout=120s; then
  "$K3S" kubectl get pods,pvc -n "$NS" -o wide || true
  "$K3S" kubectl get events -n "$NS" --sort-by=.lastTimestamp | tail -n 40 || true
  exit 1
fi
phase=$($K3S kubectl get pvc local-path-smoke -n "$NS" -o jsonpath='{.status.phase}')
if [[ "$phase" != Bound ]]; then
  echo "[ERROR] PVC phase is $phase, expected Bound."
  exit 1
fi
"$K3S" kubectl get pods,pvc -n "$NS" -o wide
PV_NAME=$($K3S kubectl get pvc local-path-smoke -n "$NS" -o jsonpath='{.spec.volumeName}')
"$K3S" kubectl get pv "$PV_NAME" -o wide
echo '[OK] Local Path provisioner dynamically created and mounted a PVC.'

echo '===== Post-smoke safety check ====='
systemctl is-active correct-backend.service
post_health=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/)
echo "correct_backend_http=$post_health"
if [[ "$post_health" != 200 ]]; then
  echo '[ERROR] Protected service health failed after PVC smoke test.'
  exit 1
fi
free -h
grep MemAvailable /proc/meminfo
if (( $(awk '/^MemAvailable:/ {print $2}' /proc/meminfo) < 2097152 )); then
  echo '[ERROR] MemAvailable fell below 2 GiB.'
  exit 1
fi
