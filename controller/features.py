"""Scrape buffer and BALP feature assembly from the live API metrics endpoint.

The Phase 2B BALP models were trained on 10-second snapshots. The controller
reproduces the same feature definitions from its own scrape history so that the
model input distribution matches training, without depending on Prometheus
retention or on the workload generator's internal counters.
"""
from __future__ import annotations

import math
import re
import time
import urllib.request
from collections import deque

_LINE = re.compile(r"^(?P<name>[a-zA-Z0-9_:]+)(?:\{(?P<labels>[^}]*)\})?\s+(?P<value>[-+0-9.eE]+)$")

LOAD = [f"prom_{kind}_{window}s" for kind in ("api_requests", "stft_arrivals", "asr_arrivals")
        for window in (10, 30, 60)] + ["stft_pending", "asr_pending"]
GAME = ["game_active_rooms_60s", "game_active_players_60s", "game_rooms_without_analysis_60s",
        "stage_created_rises_10s", "stage_joined_rises_10s", "stage_evidence_rises_10s",
        "stage_analysis_rises_10s", "stage_conclusion_rises_10s", "stage_revealed_rises_10s",
        "metric_evidence_access_10s", "metric_clue_share_10s", "metric_role_select_10s",
        "metric_report_share_10s", "metric_conclusion_10s"]


def parse_metrics(text: str) -> dict:
    result = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        match = _LINE.match(line.strip())
        if not match:
            continue
        labels = {}
        if match.group("labels"):
            for part in match.group("labels").split(","):
                if "=" in part:
                    key, value = part.split("=", 1)
                    labels[key.strip()] = value.strip().strip('"')
        key = (match.group("name"), tuple(sorted(labels.items())))
        try:
            result[key] = float(match.group("value"))
        except ValueError:
            continue
    return result


def _sum(result: dict, name: str, **labels) -> float:
    total = 0.0
    for (metric, pairs), value in result.items():
        if metric != name:
            continue
        if all(dict(pairs).get(key) == str(val) for key, val in labels.items()):
            total += value
    return total


def _gauge(result: dict, name: str, **labels) -> float | None:
    for (metric, pairs), value in result.items():
        if metric != name:
            continue
        if all(dict(pairs).get(key) == str(val) for key, val in labels.items()):
            return value
    return None


class MetricsBuffer:
    def __init__(self, url: str, capacity: int = 40):
        self.url = url.rstrip("/")
        self.samples: deque = deque(maxlen=capacity)

    def scrape(self) -> dict:
        with urllib.request.urlopen(self.url + "/api/metrics", timeout=8) as response:
            payload = parse_metrics(response.read().decode("utf-8", "replace"))
        self.samples.append((time.time(), payload))
        return payload

    def _counter_total(self, payload: dict, kind: str) -> float | None:
        if kind == "api_requests":
            return _sum(payload, "game_business_requests_total")
        if kind == "stft_arrivals":
            return _sum(payload, "game_events_total", event="stft_submitted")
        if kind == "asr_arrivals":
            return _sum(payload, "game_events_total", event="asr_submitted")
        return None

    def increase(self, kind: str, window_seconds: float) -> float | None:
        if len(self.samples) < 2:
            return None
        now, payload = self.samples[-1]
        current = self._counter_total(payload, kind)
        if current is None:
            return None
        target = now - window_seconds
        older = [(t, p) for t, p in self.samples if t <= target]
        if older:
            base_t, base_payload = older[-1]
        else:
            base_t, base_payload = self.samples[0]
            if now - base_t < window_seconds * 0.6:
                return None
        base = self._counter_total(base_payload, kind)
        if base is None:
            return None
        value = current - base
        if value < 0:  # counter reset (API restart)
            return None
        span = max(1e-6, now - base_t)
        if span < window_seconds:
            value = value * window_seconds / span
        return max(0.0, value)

    def _event_increase(self, event: str, window_seconds: float = 10.0) -> float | None:
        if len(self.samples) < 2:
            return None
        now, payload = self.samples[-1]
        current = _sum(payload, "game_events_total", event=event)
        target = now - window_seconds
        older = [(t, p) for t, p in self.samples if t <= target]
        base_payload = older[-1][1] if older else self.samples[0][1]
        base = _sum(base_payload, "game_events_total", event=event)
        value = current - base
        return max(0.0, value) if value >= 0 else None

    def stage_rises(self, window_seconds: float = 10.0) -> dict:
        now = self.samples[-1][0] if self.samples else 0.0
        rises = {stage: 0.0 for stage in ("created", "joined", "evidence", "analysis", "conclusion", "revealed")}
        previous = None
        for t, payload in self.samples:
            if now - t > window_seconds + 10:
                continue
            current = {stage: _gauge(payload, "game_rooms_by_stage", stage=stage) for stage in rises}
            if previous is not None and t - previous[0] <= 20:
                for stage in rises:
                    if current[stage] is not None and previous[1][stage] is not None:
                        rises[stage] += max(0.0, current[stage] - previous[1][stage])
            previous = (t, current)
        return {f"stage_{stage}_rises_10s": value for stage, value in rises.items()}

    def features(self) -> dict | None:
        """Return the BALP feature row, or None when history is insufficient."""
        if len(self.samples) < 3:
            return None
        _, payload = self.samples[-1]
        row = {}
        for kind in ("api_requests", "stft_arrivals", "asr_arrivals"):
            for window in (10, 30, 60):
                value = self.increase(kind, window)
                if value is None:
                    return None
                row[f"prom_{kind}_{window}s"] = value
        stft_pending = _gauge(payload, "analysis_tasks_by_type_status", task_type="stft", status="pending")
        asr_pending = _gauge(payload, "analysis_tasks_by_type_status", task_type="asr", status="pending")
        row["stft_pending"] = float(stft_pending if stft_pending is not None
                                    else (_gauge(payload, "analysis_pending_tasks") or 0.0))
        row["asr_pending"] = float(asr_pending if asr_pending is not None else 0.0)
        for name in ("game_active_rooms_60s", "game_active_players_60s", "game_rooms_without_analysis_60s"):
            value = _gauge(payload, name)
            if value is None:
                return None
            row[name] = float(value)
        row.update(self.stage_rises())
        for event, column in (("evidence_access", "metric_evidence_access_10s"),
                              ("clue_shared", "metric_clue_share_10s"),
                              ("role_selected", "metric_role_select_10s"),
                              ("report_shared", "metric_report_share_10s"),
                              ("conclusion_submitted", "metric_conclusion_10s")):
            value = self._event_increase(event)
            if value is None:
                return None
            row[column] = value
        if any(not math.isfinite(v) for v in row.values()):
            return None
        return row
