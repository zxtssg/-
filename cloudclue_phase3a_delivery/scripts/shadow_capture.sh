#!/bin/bash
# Final shadow-mode capture: idle -> ASR burst -> drain, no Kubernetes changes.
set -u
K='/usr/local/bin/k3s kubectl -n cloudclue'
ROOT=/home/ubuntu/cloudclue
OUT=$ROOT/experiments/phase3a
CFG=$OUT/shadow_config.yaml
rm -f "$OUT/shadow_mode_results.csv"

$K scale deployment/asr-worker --replicas=1 >/dev/null 2>&1
$K scale deployment/stft-worker --replicas=1 >/dev/null 2>&1
sleep 5

sed -e 's#^decisions_csv: .*#decisions_csv: '"$OUT"'/shadow_mode_results.csv#' \
    "$ROOT/controller/controller_config.yaml" | sed '1s/^\xEF\xBB\xBF//' > "$CFG"
grep -E '^(mode|decisions_csv)' "$CFG"

sudo -u ubuntu nohup python3 "$ROOT/controller/controller.py" --config "$CFG" --duration 200 \
  > "$OUT/shadow_capture.log" 2>&1 &
pid=$!
sleep 20
echo "burst 6 ASR:"; sudo -u ubuntu python3 "$ROOT/experiments/phase3a_burst.py" --count 6 --audio speech-30s-v1 --prefix "P3A shadow"
sleep 70
echo "mixed 2 STFT:"
sudo -u ubuntu python3 - <<'PY'
import json, urllib.request
API = "http://10.43.36.183:8000"
def call(method, path, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if token: headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode(); headers["Content-Type"] = "application/json"
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)
ids = []
for end, method in ((8, "mix"), (4, "left")):
    room = call("POST", "/api/rooms", payload={"name": "P3A shadow stft"})
    code, token = room["code"], room["token"]
    call("POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
    ids.append(call("POST", f"/api/rooms/{code}/analysis", token, {"start": 0, "end": end, "method": method})["id"])
print(json.dumps({"stft": ids}))
PY
wait $pid
echo "== shadow rows =="
wc -l "$OUT/shadow_mode_results.csv"
awk -F, 'NR==1 || $9>0 || $6!=$4' "$OUT/shadow_mode_results.csv" | head -n 25
