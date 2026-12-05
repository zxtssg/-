#!/bin/sh
set -eu
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROJECT_DIR=${PROJECT_DIR:-"$SCRIPT_DIR/../.."}
KUBECTL=${KUBECTL:-kubectl}
"$KUBECTL" -n other-clue delete hpa other-clue-api --ignore-not-found
"$KUBECTL" -n other-clue scale deployment/other-clue-api --replicas=1
"$KUBECTL" -n other-clue rollout status deployment/other-clue-api --timeout=180s
"$KUBECTL" -n other-clue patch resourcequota other-clue-budget --type=merge -p '{"spec":{"hard":{"limits.cpu":"600m","limits.memory":"1536Mi"}}}'
cp "$SCRIPT_DIR/originals/quota.yaml" "$PROJECT_DIR/deploy/k8s/overlays/ecs-low/quota.yaml"
cp "$SCRIPT_DIR/originals/kustomization.yaml" "$PROJECT_DIR/deploy/k8s/overlays/ecs-low/kustomization.yaml"
rm -f "$PROJECT_DIR/deploy/k8s/autoscaling/api-hpa-cpu.yaml"
printf '%s\n' 'Rollback complete: HPA removed; API replicas set to 1; quota limits restored; local manifests restored.'
