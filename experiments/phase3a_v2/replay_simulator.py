"""Event-driven replay simulator (Phase 3A-V2-R1).

Two independent Worker pools (ASR and STFT), FIFO claiming, start-up latency for
new Pods, and resource accounting over a fixed observation window. Real task
durations complete tasks; online policies only ever see their own estimates.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy_v2 as v2  # noqa: E402

SLO = 20.0
CONTROL_PERIOD = 5.0
TAIL_SECONDS = 120.0
MEAN_COST = {"asr": 2.2, "stft": 0.09}
CPU_LIMIT = {"asr": 1.0, "stft": 0.5}
MAX_REPLICAS = {"asr": 3, "stft": 3}
POLICIES = ["FIXED", "QUEUE", "QUEUE-V2", "TARA", "MEAN-WORK-V2", "TARA-V2", "ORACLE"]


@dataclass
class TraceTask:
    task_id: int
    kind: str
    arrival: float
    actual: float
    predicted: float


@dataclass
class Pool:
    kind: str
    capacity: int = 1
    idle: int = 1
    starting: list = field(default_factory=list)
    running: list = field(default_factory=list)
    pending: deque = field(default_factory=deque)

    @property
    def busy(self) -> int:
        return len(self.running)


class Sim:
    def __init__(self, trace: list, policy: str, fixed_pool=1, replica_timeline: dict | None = None):
        self.policy = policy
        self.trace = trace
        self.pools = {"asr": Pool("asr", fixed_pool, fixed_pool), "stft": Pool("stft", fixed_pool, fixed_pool)}
        self.estimator = _estimator()
        self.guards = {kind: v2.ReplicaGuard(v2=policy.endswith("-V2") or policy == "ORACLE")
                       for kind in self.pools}
        self.timeline = replica_timeline or {}
        self.waits, self.e2e = {}, {}
        self.core_seconds = 0.0
        self.changes = {"asr": 0, "stft": 0}
        self.unnecessary = 0
        self.decisions = []
        self.events = []
        self.seq = 0
        self.now = 0.0

    # -- state passed to the policy -------------------------------------
    def state(self, kind: str) -> v2.State:
        pool = self.pools[kind]
        pending = [v2.Task(t.task_id, t.arrival, t.actual, self._estimate(t), t.kind) for t in pool.pending]
        remaining = []
        for finish, start, task in pool.running:
            estimate = self._estimate(task)
            remaining.append(max(0.0, estimate - (self.now - start)))
        return v2.State(now=self.now, pool=kind, pending=pending, running_remaining=remaining,
                        idle_workers=pool.idle, starting=list(pool.starting), capacity=pool.capacity)

    def _estimate(self, task: TraceTask) -> float:
        if self.policy in ("FIXED", "QUEUE"):
            return 0.0
        if self.policy == "QUEUE-V2":
            return 1.0
        if self.policy == "MEAN-WORK-V2":
            return MEAN_COST[task.kind]
        if self.policy in ("TARA", "TARA-V2"):
            return task.predicted
        return task.actual  # ORACLE only

    # -- event plumbing --------------------------------------------------
    def push(self, when: float, kind: str, payload=None):
        self.seq += 1
        heapq.heappush(self.events, (when, self.seq, kind, payload))

    def run(self) -> dict:
        for task in self.trace:
            self.push(task.arrival, "arrival", task)
        self.push(0.0, "control")
        window_end = max((task.arrival for task in self.trace), default=0.0) + TAIL_SECONDS
        last = 0.0
        while self.events:
            when, _, kind, payload = heapq.heappop(self.events)
            if when > window_end:
                break
            self._account(when - last)
            last = when
            self.now = when
            if kind == "arrival":
                self.pools[payload.kind].pending.append(payload)
            elif kind == "complete":
                pool = self.pools[payload["kind"]]
                pool.running = [item for item in pool.running if item[2].task_id != payload["task"].task_id]
                pool.idle += 1
                self.e2e[payload["task"].task_id] = when - payload["task"].arrival
            elif kind == "ready":
                pool = self.pools[payload]
                pool.starting = [ready for ready in pool.starting if ready > when]
                pool.idle += 1
            elif kind == "control":
                self._control()
                self.push(when + CONTROL_PERIOD, "control")
            self._dispatch()
        for task in self.trace:
            self.waits.setdefault(task.task_id, window_end - task.arrival)
        waits, e2e = list(self.waits.values()), list(self.e2e.values())
        return {
            "tasks": len(self.trace),
            "asr_tasks": sum(1 for t in self.trace if t.kind == "asr"),
            "stft_tasks": sum(1 for t in self.trace if t.kind == "stft"),
            "p95_wait_seconds": _p95(waits),
            "p95_e2e_seconds": _p95(e2e),
            "slo_violation_rate": round(sum(1 for w in waits if w > SLO) / len(waits), 4) if waits else 0.0,
            "allocated_core_seconds": round(self.core_seconds, 1),
            "replica_changes": self.changes["asr"] + self.changes["stft"],
            "unnecessary_scale_ups": self.unnecessary,
            "max_wait_seconds": round(max(waits), 2) if waits else 0.0,
        }

    def _account(self, span: float):
        if span <= 0:
            return
        for kind, pool in self.pools.items():
            self.core_seconds += span * pool.capacity * CPU_LIMIT[kind]

    def _control(self):
        for kind, pool in self.pools.items():
            if kind in self.timeline:
                target = self._timeline_target(kind)
                self._apply(kind, target, "recorded_timeline")
                continue
            if self.policy == "FIXED":
                target, reason, detail = 1, "fixed", {}
            elif self.policy in ("QUEUE", "QUEUE-V2"):
                need = max(1, math.ceil(len(pool.pending) / 2))
                detail = {"violations": 0, "max_wait": 0.0}
                target, reason = self.guards[kind].apply(self.now, pool.capacity, need, detail)
            elif self.policy == "TARA":
                work = sum(self._estimate(task) for task in pool.pending)
                for finish, start, task in pool.running:
                    work += max(0.0, self._estimate(task) - (self.now - start))
                need = math.ceil(work / 25.0) if work > 0 else 0
                detail = {"violations": 0, "max_wait": 0.0}
                target, reason = self.guards[kind].apply(self.now, pool.capacity, max(1, need), detail)
            else:
                target, detail = v2.choose_replicas(self.state(kind), 1, MAX_REPLICAS[kind], slo=SLO)
                target, reason = self.guards[kind].apply(self.now, pool.capacity, target, detail)
            self.decisions.append({"policy": self.policy, "pool": kind, "time": round(self.now, 1),
                                   "capacity": pool.capacity, "target": target, "reason": reason,
                                   "pending": len(pool.pending), "busy": pool.busy,
                                   "violations": detail.get("violations"),
                                   "max_wait": round(detail.get("max_wait", 0.0), 2)})
            self._apply(kind, target, reason)

    def _timeline_target(self, kind: str) -> int:
        entries = self.timeline[kind]
        target = entries[0][1] if entries else 1
        for when, capacity in entries:
            if when <= self.now:
                target = capacity
        return target

    def _apply(self, kind: str, target: int, reason: str):
        pool = self.pools[kind]
        target = max(1, min(MAX_REPLICAS[kind], target))
        if target > pool.capacity:
            for _ in range(target - pool.capacity):
                pool.starting.append(self.now + v2.POD_READY_SECONDS)
                self.push(self.now + v2.POD_READY_SECONDS, "ready", kind)
            if not pool.pending:
                self.unnecessary += 1
            pool.capacity = target
            self.changes[kind] += 1
        elif target < pool.capacity:
            pool.capacity = target
            pool.idle = min(pool.idle, max(0, target - pool.busy - len(pool.starting)))
            self.changes[kind] += 1

    def _dispatch(self):
        for kind, pool in self.pools.items():
            while pool.pending and pool.idle > 0:
                task = pool.pending.popleft()
                self.waits[task.task_id] = self.now - task.arrival
                pool.idle -= 1
                pool.running.append((self.now + task.actual, self.now, task))
                self.push(self.now + task.actual, "complete", {"kind": kind, "task": task})


def _p95(values: list) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[max(0, int(round(0.95 * (len(ordered) - 1))))], 3)


def _estimator() -> v2.CostEstimator:
    return v2.CostEstimator(str(Path(__file__).resolve().parents[2] / "controller/models"))


def _frame_to_tasks(frame: pd.DataFrame, origin: float | None = None) -> list:
    estimator = _estimator()
    frame = frame.sort_values("created_at")
    base = (pd.to_datetime(frame.created_at, utc=True).min() if origin is None
            else pd.Timestamp(origin, unit="s", tz="UTC"))
    rows = []
    for row in frame.itertuples(index=False):
        arrival = (pd.Timestamp(row.created_at) - base).total_seconds()
        duration = max(0.02, float(row.execution_seconds))
        if row.task_type == "asr":
            predicted = estimator.asr_seconds(float(row.audio_duration_seconds),
                                              float(getattr(row, "worker_cpu_limit_millicores", 1000) or 1000))
        else:
            interval = float(getattr(row, "analysis_end_seconds", 0) or 0) - float(
                getattr(row, "analysis_start_seconds", 0) or 0)
            predicted = estimator.stft_seconds(interval)
        rows.append(TraceTask(int(row.task_id), row.task_type, arrival, duration, predicted))
    rows.sort(key=lambda item: item.arrival)
    return rows


def load_traces(root: Path, split: str) -> dict:
    if split == "calibration":
        tasks = pd.read_json(root / "experiments/phase3a/comparison_tasks.jsonl", lines=True)
        tasks["epoch"] = pd.to_datetime(tasks.created_at, utc=True).astype("int64") // 10**9
        runs = pd.read_csv(root / "experiments/phase3a/comparison/runs.csv")
        traces = {}
        for run in runs.itertuples(index=False):
            start = pd.Timestamp(run.started_at).timestamp()
            end = pd.Timestamp(run.finished_at).timestamp()
            subset = tasks[(tasks.epoch >= start) & (tasks.epoch <= end)]
            if len(subset):
                traces[f"p3a_{run.scenario}_r{run.repeat}_{run.controller}"] = _frame_to_tasks(subset)
        active = pd.read_json(root / "experiments/phase3a/active_test_tasks.jsonl", lines=True)
        traces["p3a_active_scaling"] = _frame_to_tasks(active)
        return traces
    frame = pd.read_csv(root / "experiments/phase2b/processed/task_records.csv")
    frame = frame[frame.success.astype(bool)]
    return {f"p2b_{name}": _frame_to_tasks(subset) for name, subset in frame.groupby("experiment_id")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--out", default="experiments/phase3a_v2/replay_results.csv")
    parser.add_argument("--decisions", default="experiments/phase3a_v2/replica_decisions.csv")
    args = parser.parse_args()
    root = Path(args.root)
    rows, decisions = [], []
    for split in ("calibration", "validation"):
        for name, trace in load_traces(root, split).items():
            for policy in POLICIES:
                sim = Sim(trace, policy)
                metrics = sim.run()
                rows.append({"split": split, "trace": name, "policy": policy, **metrics})
                for row in sim.decisions:
                    decisions.append({"split": split, "trace": name, **row})
    results = pd.DataFrame(rows)
    results.to_csv(root / args.out, index=False)
    pd.DataFrame(decisions).to_csv(root / args.decisions, index=False)
    summary = results.groupby(["split", "policy"])[
        ["p95_wait_seconds", "p95_e2e_seconds", "slo_violation_rate", "allocated_core_seconds",
         "replica_changes"]].mean().round(3)
    print(summary.to_string())
    print(json.dumps({"traces": int(results.trace.nunique()), "rows": len(results)}))


if __name__ == "__main__":
    main()
