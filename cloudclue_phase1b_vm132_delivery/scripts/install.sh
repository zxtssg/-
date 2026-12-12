#!/usr/bin/env bash
set -euo pipefail

K3S_VERSION='v1.37.3+k3s1'
PROJECT=/home/ubuntu/cloudclue
BASELINE="$PROJECT/system-baseline"
CONFIG=/etc/rancher/k3s/config.yaml

if [[ ${EUID} -ne 0 ]]; then echo 'Run with sudo from the ubuntu SSH session.' >&2; exit 2; fi
if [[ ! -d "$PROJECT" ]]; then echo "Missing project directory: $PROJECT" >&2; exit 2; fi
if ! systemctl is-active --quiet correct-backend.service; then echo 'STOP: correct-backend.service is not active.' >&2; exit 3; fi
if ! curl -fsS --max-time 5 http://127.0.0.1:8000/ >/dev/null; then echo 'STOP: existing correction health endpoint failed.' >&2; exit 3; fi
avail_kib=$(awk '/MemAvailable:/ {print $2}' /proc/meminfo)
if (( avail_kib < 2097152 )); then echo "STOP: MemAvailable below 2GiB (${avail_kib} KiB)." >&2; exit 3; fi
if systemctl is-active --quiet k3s; then echo 'STOP: K3s service is already active; do not reinstall.' >&2; exit 3; fi
if ip route | grep -Eq '(^| )(10\.42\.|10\.43\.)'; then echo 'STOP: detected route overlap with planned K3s Pod/Service CIDRs.' >&2; exit 3; fi
for port in 6443 10250 8472; do
  if ss -H -lntup | grep -Eq ":${port}([[:space:]]|$)"; then echo "STOP: port $port is already in use." >&2; exit 3; fi
done

mkdir -p "$BASELINE" "$PROJECT/install-assets"
chmod 700 "$BASELINE" "$PROJECT/install-assets"
date -Is > "$BASELINE/captured_at.txt"
systemctl is-active correct-backend.service > "$BASELINE/correct-backend.active.txt"
ps -C python -o pid,ppid,etime,rss,args --no-headers > "$BASELINE/python-processes.txt"
free -b > "$BASELINE/free.txt"
df -B1 / > "$BASELINE/disk.txt"
ip -brief address > "$BASELINE/ip-addresses.txt"
ip route > "$BASELINE/routes.txt"
ss -lntup > "$BASELINE/listeners.txt"
iptables-save > "$BASELINE/iptables.txt" 2>&1 || true
nft list ruleset > "$BASELINE/nft-ruleset.txt" 2>&1 || true
chmod 600 "$BASELINE"/*

mkdir -p /etc/rancher/k3s
EXPECTED_CONFIG=$(mktemp)
trap 'rm -f "$EXPECTED_CONFIG"' EXIT
cat > "$EXPECTED_CONFIG" <<'YAML'
write-kubeconfig-mode: "0600"
node-ip: 192.168.207.132
flannel-iface: ens18
cluster-cidr: 10.42.0.0/16
service-cidr: 10.43.0.0/16
disable:
  - traefik
  - servicelb
kubelet-arg:
  - fail-swap-on=false
YAML
if [[ -e "$CONFIG" ]]; then
  if ! cmp -s "$EXPECTED_CONFIG" "$CONFIG"; then echo 'STOP: existing K3s config differs from this project plan.' >&2; exit 3; fi
  echo 'Reusing matching project K3s config from the previous interrupted attempt.'
else
  install -m 0600 "$EXPECTED_CONFIG" "$CONFIG"
fi
curl -fsSL --retry 3 --connect-timeout 10 https://get.k3s.io -o "$PROJECT/install-assets/install-k3s.sh"
sha256sum "$PROJECT/install-assets/install-k3s.sh" > "$BASELINE/install-script.sha256"
RELEASE_URL="https://github.com/k3s-io/k3s/releases/download/${K3S_VERSION//+/%2B}"
curl -fsSL --retry 5 --retry-all-errors --connect-timeout 10 "$RELEASE_URL/sha256sum-amd64.txt" -o "$PROJECT/install-assets/k3s-sha256sum-amd64.txt"
EXPECTED_SHA=$(awk '$2 == "k3s" {print $1}' "$PROJECT/install-assets/k3s-sha256sum-amd64.txt")
if [[ -z "$EXPECTED_SHA" ]]; then echo 'STOP: official K3s checksum for the k3s binary was not found.' >&2; exit 4; fi
curl -fL --retry 5 --retry-all-errors --connect-timeout 10 "$RELEASE_URL/k3s" -o "$PROJECT/install-assets/k3s"
ACTUAL_SHA=$(sha256sum "$PROJECT/install-assets/k3s" | awk '{print $1}')
if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then echo 'STOP: K3s binary checksum mismatch.' >&2; exit 4; fi
install -m 0755 "$PROJECT/install-assets/k3s" /usr/local/bin/k3s
INSTALL_K3S_VERSION="$K3S_VERSION" INSTALL_K3S_EXEC='server' INSTALL_K3S_SKIP_DOWNLOAD=true sh "$PROJECT/install-assets/install-k3s.sh"

echo 'K3s installed. Checking local cluster and original service:'
systemctl is-active k3s
k3s kubectl get nodes -o wide
curl -fsS -i --max-time 5 http://127.0.0.1:8000/
avail_kib=$(awk '/MemAvailable:/ {print $2}' /proc/meminfo)
echo "MemAvailable after installation: ${avail_kib} KiB"
if (( avail_kib < 2097152 )); then echo 'STOP: MemAvailable below 2GiB; do not deploy CloudClue.' >&2; exit 4; fi
echo 'Review Node Ready, CoreDNS, metrics-server and local-path-provisioner before deploying CloudClue.'
