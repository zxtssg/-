#!/usr/bin/env python3
"""Restart only CloudClue worker/MySQL pods and verify queued task and PVC data."""
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "http://10.43.36.183:8000"
KUBECTL = ["/usr/local/bin/k3s", "kubectl", "-n", "cloudclue"]
OUT = Path("/home/ubuntu/cloudclue/experiments/results/restart-recovery.json")


def kube(*args, timeout=300):
    return subprocess.run(KUBECTL + list(args), check=True, text=True,
                          capture_output=True, timeout=timeout).stdout.strip()


def api(method, path, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(API + path, method=method, headers=headers, data=data)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def guard():
    available = next(int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
                     if line.startswith("MemAvailable:"))
    assert available >= 2097152, f"MemAvailable below 2 GiB: {available} KiB"
    subprocess.run(["systemctl", "is-active", "--quiet", "correct-backend.service"], check=True)
    with urllib.request.urlopen("http://127.0.0.1:8000/", timeout=5) as response:
        assert response.status == 200
    return available


def wait_task(code, token, task_id, deadline):
    while time.monotonic() < deadline:
        try:
            task = api("GET", f"/api/rooms/{code}/analysis/{task_id}", token)
        except urllib.error.HTTPError as error:
            if error.code in (502, 503, 504):
                time.sleep(1)
                continue
            raise
        if task["status"] in ("succeeded", "failed"):
            return task
        time.sleep(1)
    raise TimeoutError(f"ASR task {task_id} did not finish")


def main():
    assert subprocess.run(["id", "-u"], capture_output=True, text=True).stdout.strip() == "0"
    initial_mem = guard()
    initial = json.loads(kube("get", "deployment/asr-worker", "-o", "json"))
    replicas = initial["spec"]["replicas"]
    assert replicas == 1, f"Expected exactly one ASR Worker, found {replicas}"
    assert json.loads(kube("get", "statefulset/mysql", "-o", "json"))["status"]["readyReplicas"] == 1
    result = {"initial_memavailable_kib": initial_mem, "worker_pending_recovery": "not_run",
              "mysql_pvc_persistence": "not_run", "original_service_http_after": None}
    room = api("POST", "/api/rooms", payload={"name": "VM132 restart verification"})
    code, token = room["code"], room["token"]
    api("POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
    result["room"] = code  # Token is deliberately never logged or written.
    try:
        guard()
        kube("scale", "deployment/asr-worker", "--replicas=0")
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            state = json.loads(kube("get", "deployment/asr-worker", "-o", "json"))
            if state["status"].get("replicas", 0) == 0:
                break
            time.sleep(1)
        else:
            raise TimeoutError("ASR Worker did not scale to zero")
        task = api("POST", f"/api/rooms/{code}/analysis/asr", token,
                   {"audio_id": "night-shift-en"})
        task_id = task["id"]
        assert api("GET", f"/api/rooms/{code}/analysis/{task_id}", token)["status"] == "pending"
        result["asr_task_id"] = task_id
    finally:
        kube("scale", "deployment/asr-worker", "--replicas=1")
        kube("rollout", "status", "deployment/asr-worker", "--timeout=300s")
    guard()
    completed = wait_task(code, token, task_id, time.monotonic() + 180)
    assert completed["status"] == "succeeded", completed.get("error")
    assert completed["result"]["transcription"]
    result["worker_pending_recovery"] = "passed"
    result["worker_duration_seconds"] = completed["duration_seconds"]

    # The room and completed task are committed in MySQL before this project-only Pod restart.
    guard()
    kube("delete", "pod/mysql-0", "--wait=true", "--timeout=180s")
    kube("wait", "--for=condition=Ready", "pod/mysql-0", "--timeout=300s")
    deadline = time.monotonic() + 120
    while True:
        try:
            state = api("GET", f"/api/rooms/{code}", token)
            old_task = api("GET", f"/api/rooms/{code}/analysis/{task_id}", token)
            break
        except (urllib.error.URLError, urllib.error.HTTPError):
            if time.monotonic() > deadline:
                raise
            time.sleep(2)
    assert state["code"] == code and state["me"]["role"] == "listener"
    assert old_task["status"] == "succeeded" and old_task["result"]["transcription"]
    result["mysql_pvc_persistence"] = "passed"
    result["final_memavailable_kib"] = guard()
    result["original_service_http_after"] = 200
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
