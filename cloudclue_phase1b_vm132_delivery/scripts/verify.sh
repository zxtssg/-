#!/usr/bin/env bash
set -euo pipefail
ROOT=/home/ubuntu/cloudclue
echo 'Original correction service:'
systemctl is-active correct-backend.service
curl -fsS -i --max-time 5 http://127.0.0.1:8000/
echo 'K3s health:'
sudo k3s kubectl get nodes -o wide
sudo k3s kubectl -n kube-system get pods -o wide
sudo k3s kubectl top nodes
sudo k3s kubectl top pods -A
echo 'CloudClue:'
sudo k3s kubectl -n cloudclue get pods,pvc,svc,jobs -o wide
echo 'Forward frontend locally with: sudo k3s kubectl -n cloudclue port-forward --address 127.0.0.1 svc/frontend 8088:80'
echo 'Then use from the workstation: ssh -L 8088:127.0.0.1:8088 vm-132 and open http://127.0.0.1:8088'
