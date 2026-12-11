#!/bin/bash
set -Eeuo pipefail
K='/usr/local/bin/k3s kubectl -n cloudclue'
echo "== before =="
$K describe resourcequota cloudclue-budget | sed -n '1,20p'
echo "== patch limits.memory 4Gi -> 5Gi (authorised by user) =="
$K patch resourcequota cloudclue-budget --type=merge -p '{"spec":{"hard":{"limits.memory":"5Gi"}}}'
echo "== after =="
$K describe resourcequota cloudclue-budget | sed -n '1,20p'
echo "== protected service =="
systemctl is-active correct-backend.service
curl -sS -o /dev/null -w 'correct_http=%{http_code}\n' --max-time 5 http://127.0.0.1:8000/
grep MemAvailable /proc/meminfo
