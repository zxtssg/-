"""Replica policies: FIXED, QUEUE, HISTORY (B1), TARA, HYBRID (TARA + B3).

Only replica counts are decided here. All modes share the same bounds, control
period, cooldown and budget checks so their comparison is fair.
"""
from __future__ import annotations

import math


def _ceil(value: float) -> int:
    return int(math.ceil(max(0.0, value) - 1e-9))


def queue_replicas(est: dict, pool: dict) -> int:
    per_replica = max(1e-6, float(pool.get("queue_tasks_per_replica", 2)))
    return _ceil(est["pending"] / per_replica)


def tara_replicas(est: dict, pool: dict) -> int:
    """Cost-aware need: parallelism required to drain the estimated work.

    The sum of predicted execution seconds already encodes serialisation: one
    worker executes one task at a time, so `work / drain_target` is exactly the
    number of serial streams needed. Keeping a separate task-count term here
    would collapse TARA back into QUEUE.
    """
    drain = max(1.0, float(pool.get("drain_target_seconds", 25)))
    work_need = _ceil(est["total_work_seconds"] / drain)
    if est["total_work_seconds"] > 0:
        work_need = max(1, work_need)
    return work_need


def history_replicas(forecast_arrivals: float | None, mean_cost_seconds: float, pool: dict) -> int:
    if forecast_arrivals is None:
        return 0
    drain = max(1.0, float(pool.get("drain_target_seconds", 25)))
    horizon_work = float(forecast_arrivals) * float(mean_cost_seconds)
    return _ceil(horizon_work / drain)


def desired_replicas(mode: str, est: dict, pool: dict, current: int,
                     forecast_arrivals: float | None, mean_cost_seconds: float,
                     fixed_replicas: int | None = None) -> tuple[int, str]:
    if mode == "fixed":
        return int(fixed_replicas if fixed_replicas is not None else current), "fixed"
    queue_need = queue_replicas(est, pool)
    if mode in ("queue", "fast_queue"):
        return queue_need, "queue"
    tara_need = tara_replicas(est, pool)
    if mode == "tara":
        return tara_need, "tara"
    if mode == "history":
        hist = history_replicas(forecast_arrivals, mean_cost_seconds, pool)
        return max(queue_need, hist), "history_b1"
    if mode == "hybrid":
        hist = history_replicas(forecast_arrivals, mean_cost_seconds, pool)
        # BALP is an auxiliary signal only: bounded by the TARA need plus one
        # extra replica, and never smaller than the TARA estimate.
        blend = min(max(tara_need, hist), tara_need + 1)
        return max(queue_need, blend), "hybrid_tara_b3"
    raise ValueError(f"unknown mode {mode}")


def clamp(need: int, pool: dict) -> int:
    low = int(pool.get("min_replicas", 1))
    high = int(pool.get("max_replicas", 2))
    return max(low, min(high, int(need)))
