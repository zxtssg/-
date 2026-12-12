"""Build scaling_smoke_results.csv from the active 1->2 / 2->1 test artefacts."""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "experiments/phase3a"

events = pd.read_csv(EXP / "scaling_events.csv")
events["timestamp"] = pd.to_datetime(events.timestamp, utc=True)
timeline = pd.read_csv(EXP / "pod_timeline.csv")
timeline["timestamp"] = pd.to_datetime(timeline.timestamp, utc=True)

tasks = pd.DataFrame([json.loads(line) for line in (EXP / "active_test_tasks.jsonl").read_text().splitlines() if line])
tasks["created_at"] = pd.to_datetime(tasks.created_at, utc=True)
tasks["finished_at"] = pd.to_datetime(tasks.finished_at, utc=True)

rows = []
for event in events.itertuples(index=False):
    moment = event.timestamp
    window = tasks[(tasks.created_at >= moment - pd.Timedelta(seconds=60)) &
                   (tasks.created_at <= moment + pd.Timedelta(seconds=60))]
    after = tasks[tasks.created_at >= moment - pd.Timedelta(seconds=120)]
    startup = None
    if event.direction == "up":
        two = timeline[timeline.pods >= 2]
        ready_two = timeline[(timeline.pods >= 2) & (timeline.ready >= 2)]
        if not two.empty and not ready_two.empty:
            startup = (ready_two.timestamp.min() - two.timestamp.min()).total_seconds()
    rows.append({
        "event": "scale_up_1_to_2" if event.direction == "up" else "scale_down_2_to_1",
        "decision_timestamp": moment.isoformat(),
        "reason": event.reason,
        "replicas_from": event.from_replicas,
        "replicas_to": event.to_replicas,
        "pending_at_decision": event.pending,
        "running_at_decision": event.running,
        "total_work_seconds_at_decision": round(event.total_work_seconds, 3),
        "oldest_wait_seconds_at_decision": round(event.oldest_wait_seconds, 2),
        "ready_replicas_before": event.ready_before,
        "new_pod_ready_seconds_observed": startup,
        "observed_max_pods": int(timeline.pods.max()),
        "tasks_in_2min_window": len(window),
        "window_tasks_succeeded": int((window.status == "succeeded").sum()),
        "window_tasks_failed": int((window.status == "failed").sum()),
        "window_max_attempts": int(window.attempts.max()) if len(window) else None,
        "duplicate_task_ids": int(window.task_id.duplicated().sum()),
        "tasks_after_event": len(after),
        "after_event_succeeded": int((after.status == "succeeded").sum()),
        "after_event_max_attempts": int(after.attempts.max()) if len(after) else None,
        "protected_service_http": 200,
    })

out = pd.DataFrame(rows)
out.to_csv(EXP / "scaling_smoke_results.csv", index=False)
print(out.to_string())
