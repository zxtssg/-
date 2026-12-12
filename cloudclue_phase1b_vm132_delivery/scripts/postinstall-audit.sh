#!/usr/bin/env bash
set -Eeuo pipefail
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
K=(/usr/local/bin/k3s kubectl)
section() { printf '\n===== %s =====\n' "$1"; }
section 'host and service protection'
date -Is
hostnamectl --static
free -h
grep MemAvailable /proc/meminfo
df -h /
uptime
systemctl is-active k3s
systemctl show k3s -p ActiveEnterTimestamp -p NRestarts -p SubState
systemctl is-active correct-backend.service
systemctl show correct-backend.service -p MainPID -p ActiveEnterTimestamp -p NRestarts
curl -sS -o /dev/null -w 'correct_backend_http=%{http_code} time=%{time_total}\n' --max-time 5 http://127.0.0.1:8000/
section 'nodes'
"${K[@]}" get nodes -o wide
"${K[@]}" describe nodes
section 'system and application pods'
"${K[@]}" get pods -A -o wide
section 'metrics'
"${K[@]}" top nodes || true
"${K[@]}" top pods -A --containers || true
section 'controllers and service resources'
"${K[@]}" get deployments -A -o wide
"${K[@]}" get statefulsets -A -o wide
"${K[@]}" get daemonsets -A -o wide
"${K[@]}" get services -A -o wide
"${K[@]}" get hpa -A
"${K[@]}" get pvc -A -o wide
"${K[@]}" get storageclass
"${K[@]}" get resourcequota -A
section 'metrics and API registrations'
"${K[@]}" get apiservice
section 'recent events'
"${K[@]}" get events -A --sort-by=.lastTimestamp | tail -n 160
section 'no secret or kubeconfig contents were collected'
