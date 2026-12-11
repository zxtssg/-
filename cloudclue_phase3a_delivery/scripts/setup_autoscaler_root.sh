#!/bin/bash
set -Eeuo pipefail
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
RUNTIME=$ROOT/.runtime

echo "== protected service =="
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/

echo "== apply RBAC =="
$K apply -f - <<'YAML'
apiVersion: v1
kind: ServiceAccount
metadata:
  name: cloudclue-autoscaler
  namespace: cloudclue
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: cloudclue-autoscaler
  namespace: cloudclue
rules:
  - apiGroups: [""]
    resources: ["pods"]
    verbs: ["get", "list"]
  - apiGroups: [""]
    resources: ["resourcequotas"]
    verbs: ["get", "list"]
  - apiGroups: ["apps"]
    resources: ["deployments"]
    verbs: ["get", "list"]
  - apiGroups: ["apps"]
    resources: ["deployments/scale"]
    resourceNames: ["asr-worker", "stft-worker"]
    verbs: ["get", "patch", "update"]
  - apiGroups: ["metrics.k8s.io"]
    resources: ["pods"]
    verbs: ["get", "list"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: cloudclue-autoscaler
  namespace: cloudclue
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: cloudclue-autoscaler
subjects:
  - kind: ServiceAccount
    name: cloudclue-autoscaler
    namespace: cloudclue
YAML

echo "== issue namespace-scoped token (8h, no admin kubeconfig) =="
$K create token cloudclue-autoscaler --duration=8h > "$RUNTIME/autoscaler.token"
cp /var/lib/rancher/k3s/server/tls/server-ca.crt "$RUNTIME/autoscaler-ca.crt"
$K get secret cloudclue-db -o jsonpath='{.data.operations-token}' | base64 -d > "$RUNTIME/operations.token"
printf '{"server":"https://127.0.0.1:6443","ca_file":"%s","token_file":"%s"}\n' \
  "$RUNTIME/autoscaler-ca.crt" "$RUNTIME/autoscaler.token" > "$RUNTIME/autoscaler-kubeconfig.json"
chown -R ubuntu:ubuntu "$RUNTIME"
chmod 600 "$RUNTIME/autoscaler.token" "$RUNTIME/operations.token" "$RUNTIME/autoscaler-kubeconfig.json"
chmod 644 "$RUNTIME/autoscaler-ca.crt"
ls -la "$RUNTIME"

echo "== deploy phase3a API image (Recreate due to quota) =="
$K patch deployment api --type=merge -p '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null}}}'
$K set image deployment/api api=cloudclue-backend:vm132-p3a
$K rollout status deployment/api --timeout=600s
$K patch deployment api --type=merge -p '{"spec":{"strategy":{"type":"RollingUpdate","rollingUpdate":{"maxSurge":"25%","maxUnavailable":"25%"}}}}'
$K get pods -o wide
curl -sS -o /dev/null -w 'api_metrics_http=%{http_code}\n' --max-time 5 http://10.43.36.183:8000/api/metrics
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/
