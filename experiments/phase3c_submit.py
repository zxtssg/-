"""Open-loop task submitter: fires tasks at pre-computed offsets, never waits."""
import argparse
import json
import threading
import time
import urllib.request
from pathlib import Path

API = "http://10.43.36.183:8000"


def call(method, path, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(payload).encode() if payload is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def prepare_rooms(count):
    rooms = []
    for _ in range(count):
        room = call("POST", "/api/rooms", payload={"name": "P3C capacity"})
        code, token = room["code"], room["token"]
        call("POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
        rooms.append((code, token))
    return rooms


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    tasks = json.loads(Path(args.trace).read_text())
    rooms = prepare_rooms(len(tasks))
    base = time.time()
    log = []
    lock = threading.Lock()

    def submit(index, audio_id, code, token):
        moment = time.time()
        try:
            task = call("POST", f"/api/rooms/{code}/analysis/asr", token, {"audio_id": audio_id})
            entry = {"index": index, "audio_id": audio_id, "task_id": task["id"],
                     "scheduled_offset": tasks[index]["offset_seconds"],
                     "submitted_epoch": moment, "offset_actual": round(moment - base, 4), "error": None}
        except Exception as exc:  # noqa: BLE001
            entry = {"index": index, "audio_id": audio_id, "task_id": None,
                     "scheduled_offset": tasks[index]["offset_seconds"],
                     "submitted_epoch": moment, "offset_actual": round(moment - base, 4), "error": str(exc)[:200]}
        with lock:
            log.append(entry)

    threads = []
    for task in tasks:
        delay = base + task["offset_seconds"] - time.time()
        if delay > 0:
            time.sleep(delay)
        code, token = rooms[task["index"]]
        thread = threading.Thread(target=submit, args=(task["index"], task["audio_id"], code, token))
        thread.start()
        threads.append(thread)
    for thread in threads:
        thread.join(timeout=30)
    Path(args.out).write_text(json.dumps({"tag": args.tag, "base_epoch": base, "tasks": log}, indent=1) + "\n")
    print(json.dumps({"tag": args.tag, "submitted": sum(1 for row in log if row["task_id"]),
                      "errors": sum(1 for row in log if row["error"])}))


if __name__ == "__main__":
    main()
