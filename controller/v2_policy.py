"""Phase 3A-V2-R1: SLO-aware cost-based replica selection (corrected simulator).

A candidate replica count is evaluated by placing the *already existing* workers
correctly:

* idle workers are free now,
* busy workers only become free after their predicted remaining time,
* workers that are still starting become free at their real ready time,
* workers the candidate needs beyond the current ones cost a full Pod start-up.

The previous revision treated new workers as immediately available, which
underestimated waits and SLO violations.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

SLO_WAIT_SECONDS = 20.0
POD_READY_SECONDS = 6.0
HORIZON_SECONDS = 150.0


@dataclass
class Task:
    task_id: int
    arrival: float
    duration: float
    estimated: float
    kind: str = "asr"


@dataclass
class State:
    now: float
    pool: str
    pending: list = field(default_factory=list)      # Task (decision estimates)
    running_remaining: list = field(default_factory=list)  # predicted seconds left per busy worker
    idle_workers: int = 1
    starting: list = field(default_factory=list)     # ready_at timestamps
    capacity: int = 1
    queue_ok: bool = True

    @property
    def busy(self) -> int:
        return len(self.running_remaining)


def _worker_free_times(state: State, target: int, startup: float = POD_READY_SECONDS) -> list:
    """Free-at times for `target` workers, respecting start-up and busy time.

    Busy workers can never be removed mid-task; idle workers are free now;
    starting workers become free at their real ready time; any remaining slot
    the candidate needs costs a full Pod start-up.
    """
    now = state.now
    free = [now + max(0.0, remaining) for remaining in state.running_remaining]
    slots = max(0, target - len(free))
    available = [now] * max(0, state.idle_workers) + [max(now, ready) for ready in sorted(state.starting)]
    free.extend(available[:slots])
    remaining_slots = slots - min(slots, len(available))
    free.extend([now + startup] * max(0, remaining_slots))
    free.sort()
    return free


def simulate_candidate(state: State, target: int, horizon: float = HORIZON_SECONDS,
                       slo: float = SLO_WAIT_SECONDS, startup: float = POD_READY_SECONDS) -> dict:
    """Forward-simulate the current queue with exactly `target` workers (FIFO)."""
    free_times = _worker_free_times(state, target, startup)
    waits, violations, max_wait = [], 0, 0.0
    for task in sorted(state.pending, key=lambda item: item.arrival):
        if not free_times:
            wait = horizon
            violations += 1
        else:
            index = min(range(len(free_times)), key=lambda i: free_times[i])
            start = max(free_times[index], task.arrival, state.now)
            free_times[index] = start + max(0.02, task.estimated)
            wait = start - task.arrival
        waits.append(wait)
        max_wait = max(max_wait, wait)
        if wait > slo:
            violations += 1
    return {
        "replicas": target,
        "violations": violations,
        "max_wait": max_wait,
        "p95_wait": sorted(waits)[int(0.95 * (len(waits) - 1))] if waits else 0.0,
        "cost": target,
        "feasible": violations == 0,
    }


def choose_replicas(state: State, low: int, high: int, slo: float = SLO_WAIT_SECONDS,
                    min_gain_seconds: float = 4.0) -> tuple[int, dict]:
    """Cheapest SLO-feasible replica count; otherwise the least harmful one."""
    if not state.queue_ok:
        # Fail-safe: an unreadable queue must never look like an empty queue.
        return state.capacity, {"reason": "queue_unavailable_hold", "feasible": None}
    if not state.pending and state.busy == 0:
        return low, {"reason": "empty_idle", "feasible": True, "violations": 0, "max_wait": 0.0,
                     "cost": low}

    candidates = [simulate_candidate(state, k, slo=slo) for k in range(low, high + 1)]
    feasible = [c for c in candidates if c["feasible"]]
    current = next((c for c in candidates if c["replicas"] == state.capacity), None)
    if feasible:
        best = min(feasible, key=lambda c: (c["cost"], c["p95_wait"]))
        if best["replicas"] > state.capacity and current and current["feasible"]:
            if current["max_wait"] - best["max_wait"] < min_gain_seconds:
                return state.capacity, {"reason": "no_meaningful_gain", **current}
        return best["replicas"], {"reason": "slo_feasible", **best}
    best = min(candidates, key=lambda c: (c["violations"], round(c["max_wait"], 1), c["cost"]))
    return best["replicas"], {"reason": "infeasible_min_violations", **best}


class ReplicaGuard:
    """Shared change control so every policy is compared under the same rules."""

    def __init__(self, low=1, high=3, cooldown=45.0, down_window=90.0, up_confirm=2, v2=False):
        self.low, self.high = low, high
        self.cooldown = cooldown
        self.down_window = down_window
        self.up_confirm = up_confirm
        self.v2 = v2
        self.last_change = -1e9
        self.up_streak = 0
        self.down_since = None

    def apply(self, now: float, current: int, target: int, detail: dict) -> tuple[int, str]:
        target = max(self.low, min(self.high, target))
        if target > current:
            self.down_since = None
            self.up_streak += 1
            if now - self.last_change < self.cooldown:
                return current, "cooldown"
            if self.v2:
                urgent = detail.get("feasible") is False or (detail.get("violations") or 0) > 0
                if urgent:
                    self.up_streak = 0
                    self.last_change = now
                    return min(target, current + 1), "v2_urgent_scale_up"
                self.up_streak = 0
                self.last_change = now
                return min(target, current + 1), "v2_scale_up"
            if self.up_streak < self.up_confirm:
                return current, f"confirming_up({self.up_streak})"
            self.up_streak = 0
            self.last_change = now
            return min(target, current + 1), "scale_up"
        self.up_streak = 0
        if target < current:
            if self.down_since is None:
                self.down_since = now
            if now - self.down_since < self.down_window:
                return current, "stabilizing_down"
            if now - self.last_change < self.cooldown:
                return current, "cooldown"
            self.down_since = None
            self.last_change = now
            return max(self.low, current - 1), "scale_down"
        self.down_since = None
        return current, "steady"


class CostEstimator:
    """Phase 3A corrected TARA models (loaded from JSON, no retraining)."""

    def __init__(self, model_dir: str):
        directory = Path(model_dir)
        self.asr = json.loads((directory / "asr_exec.json").read_text())
        self.stft = json.loads((directory / "stft_exec.json").read_text())

    @staticmethod
    def _linear(document: dict, values: list) -> float:
        return sum(c * v for c, v in zip(document["coef"], values)) + document["intercept"]

    def asr_seconds(self, duration: float | None, cpu_millicores: float = 1000.0, threads: int = 1) -> float:
        if duration is None or duration <= 0:
            return 2.2
        cpu_frac = cpu_millicores / 1000.0
        values = [duration, math.log1p(duration), duration * cpu_frac, cpu_frac, float(threads)]
        if duration > self.asr["train_max_duration_seconds"]:
            raw = self._linear(self.asr["duration_fallback"], [duration])
        else:
            raw = self._linear(self.asr["format_free"], values)
        return max(0.05, min(max(raw, self.asr["clip_low"]), self.asr["clip_high"]))

    def stft_seconds(self, interval: float | None) -> float:
        if interval is None or interval <= 0:
            return 0.09
        return max(0.02, self._linear(self.stft, [interval]))
