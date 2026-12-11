import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
rows = []
for path in (ROOT / "experiments/phase2b/results-formal").glob("*-api-events.jsonl"):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            rows.append(json.loads(line))
events = pd.DataFrame(rows)
tasks = events[events.route.fillna("").str.contains("arrival")]
times = np.sort(pd.to_numeric(tasks.epoch, errors="coerce").dropna().astype("int64").unique())
facts = json.loads((ROOT / "experiments/phase3c/historical_facts.json").read_text())
facts["task_submissions"] = int(len(tasks))
for window in (10, 30, 60):
    counts, start = [], times.min()
    while start < times.max():
        counts.append(int(((times >= start) & (times < start + window)).sum()))
        start += window
    series = np.array(counts, dtype=float)
    facts[f"task_arrivals_per_{window}s"] = {
        "mean": round(float(series.mean()), 3), "p95": round(float(np.percentile(series, 95)), 2),
        "max": int(series.max()), "rate_per_second_mean": round(float(series.mean() / window), 4)}
gaps = np.diff(times)
bursts, current = [], 1
for gap in gaps:
    if gap <= 2.0:
        current += 1
    else:
        bursts.append(current)
        current = 1
bursts.append(current)
facts["task_burst_max"] = int(np.max(bursts))
facts["task_burst_p95"] = float(np.percentile(bursts, 95))
facts["task_max_events_per_5s"] = int(max(((times >= t) & (times < t + 5)).sum() for t in times))
(ROOT / "experiments/phase3c/historical_facts.json").write_text(json.dumps(facts, indent=2) + "\n")
print(json.dumps({k: facts[k] for k in facts if "task_arrivals" in k or k.startswith("task_")}, indent=2))
