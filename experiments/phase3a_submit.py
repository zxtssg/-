"""Submit a paired task set (ASR / STFT) through the real API."""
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


def submit_asr(audio_id, label):
    room = call("POST", "/api/rooms", payload={"name": label})
    code, token = room["code"], room["token"]
    call("POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
    return call("POST", f"/api/rooms/{code}/analysis/asr", token, {"audio_id": audio_id})["id"]


def submit_stft(spec, label):
    room = call("POST", "/api/rooms", payload={"name": label})
    code, token = room["code"], room["token"]
    call("POST", f"/api/rooms/{code}/role", token, {"role": "listener"})
    payload = {"start": 0.0, "end": float(spec.get("end", 8)), "method": spec.get("method", "mix")}
    return call("POST", f"/api/rooms/{code}/analysis", token, payload)["id"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", required=True, help="JSON file with {'asr': [...], 'stft': [...]}")
    parser.add_argument("--label", default="P3A comparison")
    args = parser.parse_args()
    spec = json.loads(open(args.spec, encoding="utf-8").read())
    submitted = {"asr": [], "stft": []}
    for audio_id in spec.get("asr", []):
        submitted["asr"].append(submit_asr(audio_id, f"{args.label} asr"))
    for item in spec.get("stft", []):
        submitted["stft"].append(submit_stft(item, f"{args.label} stft"))
    print(json.dumps(submitted))


if __name__ == "__main__":
    main()
