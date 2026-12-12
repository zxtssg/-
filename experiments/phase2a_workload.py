"""Real HTTP three-role workload and 10-second Prometheus snapshot pre-experiment."""
from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

SCENARIOS = ("A_stable", "B_ramp", "C_analysis_burst", "D_mixed")
METRICS = ("game_active_rooms", "game_active_players", "game_rooms_by_stage",
           "analysis_tasks_by_type_status", "cloudclue_pod_cpu_usage_cores",
           "cloudclue_pod_memory_usage_bytes", "cloudclue_deployment_replicas",
           "cloudclue_container_cpu_throttled_seconds_total",
           "http_requests_total", "game_events_total", "up")
PROM_QUERY = '{__name__=~"' + '|'.join(METRICS) + '"}'
ROUTES = ("room_create", "join", "role", "clue_access", "clue_share", "stft_arrival",
          "asr_arrival", "task_poll", "report_share", "conclusion", "reveal", "other")


def utc():
    return datetime.now(timezone.utc).isoformat()


def http_json(url, method="GET", token=None, payload=None, timeout=15):
    headers = {"Accept": "application/json"}
    if token: headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, json.load(response)


def host_guard():
    lines = Path("/proc/meminfo").read_text().splitlines()
    fields = {line.split(':', 1)[0]: int(line.split()[1]) for line in lines if line.startswith(("MemAvailable:", "SwapTotal:", "SwapFree:"))}
    available = fields["MemAvailable"]
    swap_used = fields["SwapTotal"] - fields["SwapFree"]
    load1 = os.getloadavg()[0]
    try:
        cpu_pressure_avg10 = float(Path("/proc/pressure/cpu").read_text().splitlines()[0].split("avg10=")[1].split()[0])
    except (OSError, ValueError, IndexError):
        cpu_pressure_avg10 = None
    active = subprocess.run(["systemctl", "is-active", "--quiet", "correct-backend.service"]).returncode == 0
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/", timeout=5) as response:
            healthy = response.status == 200
    except Exception:
        healthy = False
    return available, swap_used, load1, cpu_pressure_avg10, active and healthy


class Run:
    def __init__(self, name, scenario, api_url, prom_url, output, seed, duration, rooms):
        self.name, self.scenario = name, scenario
        self.api_url, self.prom_url = api_url.rstrip('/'), prom_url.rstrip('/')
        self.output, self.rng = output, random.Random(seed)
        self.duration, self.room_count = duration, rooms
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.events, self.rooms, self.snapshots, self.raw = [], [], [], []
        self.failures = []
        self.begun = None

    def call(self, method, path, route, token=None, payload=None):
        start = time.time()
        status = None
        try:
            status, value = http_json(self.api_url + path, method, token, payload)
            return value
        except urllib.error.HTTPError as error:
            status = error.code
            raise RuntimeError(f"{route} HTTP {status}") from error
        finally:
            with self.lock:
                self.events.append({"timestamp": utc(), "epoch": start, "experiment_id": self.name,
                                    "route": route, "status": status,
                                    "latency_seconds": time.time() - start})

    def pause(self, rng, low=.15, high=1.4):
        if self.stop.wait(rng.uniform(low, high)):
            raise RuntimeError("stopped by safety guard")

    def wait_task(self, code, token, task_id):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline and not self.stop.is_set():
            task = self.call("GET", f"/api/rooms/{code}/analysis/{task_id}", "task_poll", token)
            if task["status"] in ("succeeded", "failed"):
                if task["status"] != "succeeded": raise RuntimeError(f"task {task_id} failed")
                return task
            self.stop.wait(.8)
        raise TimeoutError(f"task {task_id} not completed")

    def one_room(self, number, offset, audio_id, seed):
        rng = random.Random(seed)
        if self.stop.wait(max(0, self.begun + offset - time.monotonic())): return
        # Room names are limited to 32 characters by the real API. The long
        # analysis-burst scenario identifier must still fit the same endpoint.
        room = self.call("POST", "/api/rooms", "room_create", payload={"name": f"P2A-{self.name}-{number}"})
        code = room["code"]
        tokens = {"listener": room["token"]}
        with self.lock:
            self.rooms.append({"session_id": code, "experiment_id": self.name, "audio_id": audio_id})
        for role in ("staff", "reporter"):
            self.pause(rng)
            joined = self.call("POST", "/api/rooms/join", "join", payload={"code": code, "name": f"P2A-{number}-{role}"})
            tokens[role] = joined["token"]
        for role in ("listener", "staff", "reporter"):
            self.pause(rng)
            self.call("POST", f"/api/rooms/{code}/role", "role", tokens[role], {"role": role})
            clues = self.call("GET", f"/api/rooms/{code}/clues", "clue_access", tokens[role])
            if not clues: raise RuntimeError("no private clues")
            clue_id = rng.choice(clues)["id"]
            self.call("GET", f"/api/rooms/{code}/clues/{clue_id}", "clue_access", tokens[role])
        for role, clue_id in (("listener", "L1"), ("staff", "E1"), ("reporter", "R1"),
                              ("staff", "E2"), ("reporter", "R3")):
            self.pause(rng)
            self.call("POST", f"/api/rooms/{code}/share", "clue_share", tokens[role], {"clue_id": clue_id})
        self.pause(rng)
        start = round(rng.uniform(0, 4.0), 2)
        end = round(rng.uniform(start + .5, 8), 2)
        method = rng.choice(("mix", "left", "right", "difference"))
        varied = self.call("POST", f"/api/rooms/{code}/analysis", "stft_arrival", tokens["listener"],
                           {"start": start, "end": end, "method": method})
        self.pause(rng)
        source = self.call("POST", f"/api/rooms/{code}/analysis", "stft_arrival", tokens["listener"],
                           {"start": 0, "end": 8, "method": "difference"})
        self.pause(rng)
        asr = self.call("POST", f"/api/rooms/{code}/analysis/asr", "asr_arrival", tokens["listener"],
                        {"audio_id": audio_id})
        for task_id in (varied["id"], source["id"], asr["id"]):
            self.wait_task(code, tokens["listener"], task_id)
        self.call("POST", f"/api/rooms/{code}/analysis/{source['id']}/publish", "report_share", tokens["listener"])
        self.call("POST", f"/api/rooms/{code}/analysis/{asr['id']}/publish", "report_share", tokens["listener"])
        self.pause(rng)
        answers = [{"question_id": "source", "option_id": "digital", "clue_id": f"F{source['id']}"},
                   {"question_id": "cause", "option_id": "scheduled", "clue_id": "E2"},
                   {"question_id": "departure", "option_id": "protect", "clue_id": "R3"}]
        conclusion = self.call("POST", f"/api/rooms/{code}/submissions", "conclusion", tokens["reporter"],
                               {"answers": answers})
        if conclusion["score"] != 3: raise RuntimeError(f"score={conclusion['score']}")
        self.call("POST", f"/api/rooms/{code}/reveal/{conclusion['id']}", "reveal", tokens["reporter"])

    def prom(self):
        url = self.prom_url + "/api/v1/query?" + urllib.parse.urlencode({"query": PROM_QUERY})
        status, data = http_json(url, timeout=8)
        if status != 200 or data["status"] != "success": raise RuntimeError("Prometheus query failed")
        return data["data"]["result"]

    def snapshot(self, index):
        timestamp, epoch = utc(), time.time()
        available, swap_used, load1, cpu_pressure, healthy = host_guard()
        if not healthy:
            self.stop.set()
            raise RuntimeError("protected service health failed")
        if available < 2097152:
            self.stop.set()
            raise RuntimeError(f"MemAvailable below 2GiB: {available}KiB")
        vector = self.prom()
        self.raw.append({"timestamp": timestamp, "experiment_id": self.name, "vector": vector})
        values = {}
        groups = {}
        for sample in vector:
            metric = sample["metric"]
            name = metric["__name__"]
            try: value = float(sample["value"][1])
            except (ValueError, TypeError): continue
            groups.setdefault(name, []).append((metric, value))
        def scalar(name):
            return sum(value for _, value in groups.get(name, []))
        stages = {label: 0 for label in ("created", "joined", "evidence", "analysis", "conclusion", "revealed")}
        for metric, value in groups.get("game_rooms_by_stage", []): stages[metric["stage"]] = value
        queues = {kind: 0 for kind in ("stft", "asr")}
        for metric, value in groups.get("analysis_tasks_by_type_status", []):
            if metric["status"] == "pending": queues[metric["task_type"]] = value
        with self.lock:
            recent = [event for event in self.events if epoch - 10 < event["epoch"] <= epoch and event["status"] is not None]
        count = lambda route: sum(event["route"] == route and 200 <= event["status"] < 300 for event in recent)
        values.update(timestamp=timestamp, experiment_id=self.name, scenario=self.scenario, sample_index=index,
            active_rooms=scalar("game_active_rooms"), active_players=scalar("game_active_players"),
            stage_created=stages["created"], stage_joined=stages["joined"],
            stage_evidence=stages["evidence"], stage_analysis=stages["analysis"],
            stage_conclusion=stages["conclusion"], stage_revealed=stages["revealed"],
            api_requests_10s=len(recent), evidence_access_10s=count("clue_access"),
            stft_arrivals_10s=count("stft_arrival"), asr_arrivals_10s=count("asr_arrival"),
            stft_pending=queues["stft"], asr_pending=queues["asr"],
            pod_cpu_usage_cores=scalar("cloudclue_pod_cpu_usage_cores"),
            pod_memory_usage_bytes=scalar("cloudclue_pod_memory_usage_bytes"),
            container_cpu_throttled_seconds_total=scalar("cloudclue_container_cpu_throttled_seconds_total"),
            api_replicas=sum(value for metric, value in groups.get("cloudclue_deployment_replicas", []) if metric["deployment"] == "api"),
            stft_replicas=sum(value for metric, value in groups.get("cloudclue_deployment_replicas", []) if metric["deployment"] == "stft-worker"),
            asr_replicas=sum(value for metric, value in groups.get("cloudclue_deployment_replicas", []) if metric["deployment"] == "asr-worker"),
            host_memavailable_kib=available, host_swap_used_kib=swap_used,
            host_load1=load1, host_cpu_psi_some_avg10=cpu_pressure,
            protected_service_http=200,
            prometheus_api_up=int(any(metric.get("job") == "cloudclue-api" and value == 1 for metric, value in groups.get("up", []))),
            prometheus_kube_up=int(any(metric.get("job") == "cloudclue-kubernetes" and value == 1 for metric, value in groups.get("up", []))))
        self.snapshots.append(values)

    def offsets(self):
        rng = self.rng
        if self.scenario == "A_stable": return [10 + i * 25 + rng.uniform(-4, 4) for i in range(self.room_count)]
        if self.scenario == "B_ramp":
            gaps = [max(7, 38 - i * 4) for i in range(self.room_count)]
            return [sum(gaps[:i]) + rng.uniform(0, 3) for i in range(self.room_count)]
        if self.scenario == "C_analysis_burst": return [75 + rng.uniform(0, 12) for _ in range(self.room_count)]
        return sorted(rng.uniform(10, 190) for _ in range(self.room_count))

    def execute(self, corpus):
        self.begun = time.monotonic()
        started_at = utc()
        offsets = self.offsets()
        with ThreadPoolExecutor(max_workers=min(self.room_count, 8)) as pool:
            corpus_offset = sum(self.name.encode()) % len(corpus)
            futures = [pool.submit(self.one_room, i, offsets[i], corpus[(i + corpus_offset) % len(corpus)],
                                   self.rng.randrange(1 << 30)) for i in range(self.room_count)]
            for future in futures:
                future.add_done_callback(lambda done: self.stop.set() if done.exception() else None)
            for tick in range(self.duration // 10):
                if self.stop.wait(max(0, self.begun + tick * 10 - time.monotonic())): break
                try: self.snapshot(tick)
                except Exception as error:
                    self.failures.append(f"snapshot {tick}: {error}")
                    self.stop.set()
                    break
            for future in as_completed(futures):
                try: future.result()
                except Exception as error: self.failures.append(str(error))
        self.output.mkdir(parents=True, exist_ok=True)
        for name, data in (("api-events", self.events), ("snapshots", self.snapshots),
                           ("prom-raw", self.raw), ("rooms", self.rooms)):
            (self.output / f"{self.name}-{name}.jsonl").write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in data), encoding="utf-8")
        return {"experiment_id": self.name, "scenario": self.scenario, "started_at": started_at,
                "finished_at": utc(), "planned_duration_seconds": self.duration,
                "rooms_created": len(self.rooms), "snapshot_count": len(self.snapshots),
                "stft_submissions": sum(event["route"] == "stft_arrival" and event["status"] == 200 for event in self.events),
                "asr_submissions": sum(event["route"] == "asr_arrival" and event["status"] == 200 for event in self.events),
                "failures": self.failures}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--prom-url", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--rooms-per-run", type=int, default=8)
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--scenarios", nargs="+", choices=SCENARIOS, default=list(SCENARIOS))
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()
    output = Path(args.output_dir)
    if (output / "experiment_manifest.json").exists():
        raise SystemExit("Refusing to overwrite an existing experiment manifest; use a fresh output directory")
    catalog = json.loads((Path(__file__).resolve().parents[1] / "backend" / "case_data" / "phase2a" / "catalog.json").read_text(encoding="utf-8"))
    corpus = [item["audio_id"] for item in catalog]
    manifest = {"phase": "2A", "api_url": args.api_url, "prom_url": args.prom_url,
                "corpus_source": "Phase1A existing 20 WAV; isolated backend/case_data/phase2a",
                "seed": args.seed, "duration_seconds_per_run": args.duration,
                "rooms_per_run": args.rooms_per_run, "runs": []}
    output.mkdir(parents=True, exist_ok=True)
    for scenario in args.scenarios:
        for repeat in range(1, args.repeats + 1):
            name = f"{scenario}-r{repeat}"
            run = Run(name, scenario, args.api_url, args.prom_url, output, args.seed + len(manifest["runs"]), args.duration, args.rooms_per_run)
            result = run.execute(corpus)
            manifest["runs"].append(result)
            (output / "experiment_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(json.dumps(result, ensure_ascii=False), flush=True)
            if result["failures"]: raise SystemExit("Safety/data failure; stopped before next run")


if __name__ == "__main__":
    main()
