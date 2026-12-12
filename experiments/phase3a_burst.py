"""Submit a short real ASR burst so the controller has a genuine queue to observe."""
import argparse
import json
import urllib.request

API = "http://10.43.36.183:8000"


def call(method, path, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--audio", default="speech-p2b-6829")
    parser.add_argument("--prefix", default="P3A burst")
    args = parser.parse_args()
    submitted = []
    for index in range(args.count):
        room = call("POST", "/api/rooms", payload={"name": f"{args.prefix} {index}"})
        code, token = room["code"], room["token"]
        call("POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
        task = call("POST", f"/api/rooms/{code}/analysis/asr", token, {"audio_id": args.audio})
        submitted.append(task["id"])
    print(json.dumps({"submitted": submitted}))


if __name__ == "__main__":
    main()
