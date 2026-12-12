"""Pending/running workload estimation for the autoscaler.

Work is expressed in seconds of single-worker execution time:
  pending work   = sum of predicted execution time of every pending task
  running work   = sum of (predicted execution - elapsed) for running tasks,
                   floored at zero so already-executed compute is never re-added
Running tasks on a different Pod than the one being added are still deducted,
because they represent compute already in flight.
"""
from __future__ import annotations

POOL_TASKS = {"asr": "asr", "stft": "stft"}


def task_input(task: dict) -> dict:
    return task.get("input") or {}


def predict_task_seconds(pool: str, task: dict, cost_models: dict, pool_config: dict) -> tuple[float, str]:
    inputs = task_input(task)
    cpu = float(pool_config.get("cpu_millicores", 1000))
    threads = int(pool_config.get("threads", 1))
    if POOL_TASKS[pool] == "asr":
        duration = inputs.get("audio_duration_seconds")
        value, source = cost_models["asr"].execution_seconds(duration, cpu, threads)
    else:
        interval = inputs.get("analysis_interval_seconds")
        value, source = cost_models["stft"].execution_seconds(interval)
    # bounds protect the estimator from a single pathological prediction
    value = max(0.02, min(float(value), 600.0))
    return value, source


def estimate(pool: str, tasks: list, cost_models: dict, pool_config: dict) -> dict:
    pending = [t for t in tasks if t.get("task_type") == pool and t.get("status") == "pending"]
    running = [t for t in tasks if t.get("task_type") == pool and t.get("status") == "running"]
    pending_work = 0.0
    running_remaining = 0.0
    sources = set()
    for task in pending:
        value, source = predict_task_seconds(pool, task, cost_models, pool_config)
        pending_work += value
        sources.add(source)
    for task in running:
        value, source = predict_task_seconds(pool, task, cost_models, pool_config)
        elapsed = float(task.get("elapsed_seconds") or 0.0)
        running_remaining += max(0.0, value - elapsed)
        sources.add(source)
    mean_pending = pending_work / len(pending) if pending else 0.0
    return {
        "pending": len(pending),
        "running": len(running),
        "pending_work_seconds": pending_work,
        "running_remaining_seconds": running_remaining,
        "total_work_seconds": pending_work + running_remaining,
        "oldest_pending_wait_seconds": max((float(t.get("wait_seconds") or 0.0) for t in pending), default=0.0),
        "mean_pending_seconds": mean_pending,
        "cost_sources": ",".join(sorted(sources)),
    }
