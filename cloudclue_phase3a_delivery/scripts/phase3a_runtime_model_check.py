"""Verify the dependency-free JSON scorers reproduce the trained models exactly."""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "controller"))
sys.path.insert(0, str(ROOT / "experiments"))

from cost_model import CostModel, StftCostModel  # noqa: E402
from features import GAME, LOAD  # noqa: E402
from forecast import Forecast  # noqa: E402

game = pd.read_csv(ROOT / "experiments/phase2b/processed/task_records.csv")
game = game[(game.task_type == "asr") & game.success.astype(bool)].head(20)

cost = CostModel(str(ROOT / "controller/models"))
worst = 0.0
for row in game.itertuples(index=False):
    value, source = cost.execution_seconds(row.audio_duration_seconds, row.worker_cpu_limit_millicores, row.worker_threads)
    bundle = joblib.load(ROOT / "experiments/phase3a/models/asr-execution_seconds-selected.joblib")
    features = np.array([[row.audio_duration_seconds, np.log1p(row.audio_duration_seconds),
                          row.audio_duration_seconds * row.worker_cpu_limit_millicores / 1000,
                          row.worker_cpu_limit_millicores / 1000, row.worker_threads]])
    if row.audio_duration_seconds > bundle["train_max_duration"]:
        expected = float(bundle["global_game"].predict([[row.audio_duration_seconds]])[0])
    else:
        expected = float(bundle["fmt_game"].predict(features)[0])
    expected = min(max(expected, bundle["low"] * 0.8), bundle["high"] * 1.6)
    worst = max(worst, abs(value - expected))
assert worst < 1e-9, worst

stft = StftCostModel(str(ROOT / "controller/models/stft_exec.json"))
stft_model = joblib.load(ROOT / "cloudclue_phase2b_delivery/models/stft-execution_seconds-T1.joblib")
for interval in (1.5, 4.0, 12.0, 30.0):
    value, _ = stft.execution_seconds(interval)
    assert abs(value - float(stft_model.predict([[interval]])[0])) < 1e-9

forecast = Forecast(str(ROOT / "controller/models"), 60)
rng = np.random.default_rng(7)
feature_rows = []
for _ in range(8):
    row = {column: float(rng.uniform(0, 50)) for column in LOAD + GAME}
    row["game_active_players_60s"] = float(rng.integers(0, 90))
    feature_rows.append(row)
for name, path in (("B1", "asr_arrivals_future_60s-B1.joblib"), ("B3", "asr_arrivals_future_60s-B3.joblib")):
    model = joblib.load(ROOT / "cloudclue_phase2b_delivery/models" / path)
    columns = LOAD + GAME if name == "B3" else LOAD
    frame = pd.DataFrame([{c: r[c] for c in columns} for r in feature_rows])
    expected = np.maximum(0, model.predict(frame))
    for row, want in zip(feature_rows, expected):
        got = forecast.predict("asr_arrivals", name, row)
        assert got is not None and abs(got - want) < 1e-6, (name, got, want)

print("runtime scorers match the trained models (linear + LightGBM traversal)")


def _run():
    return None
