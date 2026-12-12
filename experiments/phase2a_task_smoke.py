"""Inspect Phase2A per-task telemetry through real API without logging bearer tokens."""
import json
import time
import urllib.request

API = "http://10.43.36.183:8000"


def call(method, path, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if token: headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


room = call("POST", "/api/rooms", payload={"name": "P2A task telemetry smoke"})
code, token = room["code"], room["token"]
call("POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
tasks = [call("POST", f"/api/rooms/{code}/analysis", token,
              {"start": 0.25, "end": 6.75, "method": "difference"}),
         call("POST", f"/api/rooms/{code}/analysis/asr", token,
              {"audio_id": "speech-60s-v3"})]
output = []
for item in tasks:
    deadline = time.monotonic() + 120
    while True:
        task = call("GET", f"/api/rooms/{code}/analysis/{item['id']}", token)
        if task["status"] in ("succeeded", "failed"): break
        if time.monotonic() > deadline: raise TimeoutError(item["id"])
        time.sleep(.5)
    assert task["status"] == "succeeded", task.get("error")
    telemetry = task["result"]["telemetry"]
    assert telemetry["cpu_time_seconds"] > 0
    assert telemetry["input_bytes"] > 0
    assert telemetry["worker_cpu_limit_millicores"] in (500, 1000)
    assert telemetry["worker_replica_count"] == 1
    output.append({"task_id": item["id"], "task_type": task["task_type"],
                   "execution_seconds": task["duration_seconds"], "telemetry": telemetry})
print(json.dumps({"room": code, "status": "passed", "tasks": output}, ensure_ascii=False))
