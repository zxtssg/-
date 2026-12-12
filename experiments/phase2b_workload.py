"""Formal, randomized HTTP workload; all requests use the deployed game API."""
import argparse
import json
import random
import subprocess
import time
from pathlib import Path

import phase2a_workload as previous

previous.METRICS += ("game_active_rooms_60s", "game_active_players_60s",
                     "game_rooms_without_analysis_60s")
previous.PROM_QUERY = '{__name__=~"' + '|'.join(previous.METRICS) + '"}'


class FormalRun(previous.Run):
    def pause(self, rng, low=.15, high=1.4):
        # A bounded long tail yields varying thought/idle times without a fixed plan.
        delay = min(8.0, max(.08, rng.lognormvariate(-.25, .8)))
        if self.stop.wait(delay):
            raise RuntimeError("stopped by safety guard")

    def offsets(self):
        count, rng = self.room_count, self.rng
        if self.scenario == "A_stable":
            return [8 + i * rng.uniform(14, 25) + rng.uniform(0, 5) for i in range(count)]
        if self.scenario == "B_ramp":
            gaps = [max(5, rng.uniform(22, 36) - i * rng.uniform(1, 2.5)) for i in range(count)]
            return [8 + sum(gaps[:i]) for i in range(count)]
        if self.scenario == "C_analysis_burst":
            center = rng.uniform(55, 115)
            return [center + rng.uniform(0, rng.uniform(5, 25)) for _ in range(count)]
        return sorted(rng.uniform(5, 220) for _ in range(count))

    def snapshot(self, index):
        super().snapshot(index)
        row = self.snapshots[-1]
        values = {sample["metric"].get("__name__"): float(sample["value"][1])
                  for sample in self.raw[-1]["vector"] if sample["metric"].get("__name__") in
                  ("game_active_rooms_60s", "game_active_players_60s", "game_rooms_without_analysis_60s")}
        for key in ("game_active_rooms_60s", "game_active_players_60s", "game_rooms_without_analysis_60s"):
            row[key] = values.get(key)
        vmstat = {}
        for line in Path('/proc/vmstat').read_text().splitlines():
            parts = line.split()
            if parts[0] in ('pswpin', 'pswpout', 'pgmajfault'):
                vmstat[parts[0]] = int(parts[1])
        row.update(vmstat)
        if any(row[key] is None for key in ("game_active_rooms_60s", "game_active_players_60s",
                                                 "game_rooms_without_analysis_60s")):
            raise RuntimeError("short-window metric missing")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--prom-url", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--repeats", type=int, default=6)
    parser.add_argument("--cooldown", type=int, default=65)
    parser.add_argument("--seed", type=int, default=20261210)
    args = parser.parse_args()
    out = Path(args.output_dir)
    if out.exists() and any(out.iterdir()):
        raise SystemExit("Refusing to overwrite nonempty output directory")
    out.mkdir(parents=True, exist_ok=True)
    catalog = json.loads((Path(__file__).resolve().parents[1] / "backend/case_data/phase2a/catalog.json").read_text())
    corpus = [item["audio_id"] for item in catalog]
    rng = random.Random(args.seed)
    schedule = [(scenario, repeat) for scenario in previous.SCENARIOS for repeat in range(1, args.repeats+1)]
    rng.shuffle(schedule)
    manifest = {"phase": "2B", "seed_audit_only": args.seed, "runs": [],
                "cooldown_seconds": args.cooldown, "planned_duration_seconds": args.duration,
                "schedule_audit_only": schedule}
    for index, (scenario, repeat) in enumerate(schedule):
        if index:
            time.sleep(args.cooldown)
        available, _, _, _, healthy = previous.host_guard()
        k3s_healthy = subprocess.run(['systemctl', 'is-active', '--quiet', 'k3s']).returncode == 0
        if not healthy or not k3s_healthy or available < 2097152:
            raise SystemExit("Protected service or memory gate failed before run")
        name = f"{scenario}-r{repeat}"
        count = rng.randint(4, 12)
        run = FormalRun(name, scenario, args.api_url, args.prom_url, out,
                        rng.randrange(1 << 30), args.duration, count)
        result = run.execute(corpus)
        manifest["runs"].append(result)
        (out / "experiment_manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
        print(json.dumps(result), flush=True)
        if result["failures"]:
            raise SystemExit("Run failed; following runs stopped")


if __name__ == "__main__":
    main()
