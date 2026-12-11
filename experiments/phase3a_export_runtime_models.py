"""Export the deployed cost/forecast models to dependency-free JSON.

The autoscaling host has no numpy/sklearn/lightgbm outside the protected
correction service's own environment, which must not be reused. The models are
therefore exported to plain coefficients (linear) and tree structures
(LightGBM) so the controller can score them with the standard library only.
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np


def export_linear(estimator, features):
    coef = np.asarray(estimator.coef_, dtype=float).ravel().tolist()
    intercept = float(np.asarray(estimator.intercept_).ravel()[0])
    return {"type": "linear", "features": features, "coef": coef, "intercept": intercept}


def flatten(node, counter):
    if "leaf_value" in node or ("split_feature" not in node and "leaf_value" in node):
        return {"leaf": float(node["leaf_value"])}
    if "leaf_index" in node and "split_feature" not in node:
        return {"leaf": float(node["leaf_value"])}
    split = int(node["split_feature"])
    entry = {
        "feature": split,
        "threshold": float(node["threshold"]),
        "decision": node.get("decision_type", "<="),
        "default_left": bool(node.get("default_left", True)),
        "missing_type": node.get("missing_type", "None"),
        "left": flatten(node["left_child"], counter),
        "right": flatten(node["right_child"], counter),
    }
    return entry


def export_trees(model, features):
    booster = model.booster_ if hasattr(model, "booster_") else model
    dump = booster.dump_model()
    trees = []
    for info in dump["tree_info"]:
        trees.append(flatten(info["tree_structure"], [0]))
    return {"type": "gbdt", "features": features, "trees": trees,
            "objective": dump.get("objective", "regression")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", default="cloudclue_phase2b_delivery/models")
    parser.add_argument("--tara", default="experiments/phase3a/models")
    parser.add_argument("--out", default="controller/models")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    features = ["audio_duration_seconds", "log_duration", "duration_x_cpu", "cpu_frac", "worker_threads"]

    for target in ("cpu_time_seconds", "execution_seconds"):
        bundle = joblib.load(Path(args.tara) / f"asr-{target}-selected.joblib")
        document = {
            "target": target,
            "format_free": export_linear(bundle["fmt_game"], features),
            "duration_fallback": export_linear(bundle["global_game"], ["audio_duration_seconds"]),
            "clip_low": float(bundle["low"]) * 0.8,
            "clip_high": float(bundle["high"]) * 1.6,
            "train_max_duration_seconds": float(bundle["train_max_duration"]),
        }
        name = "asr_cpu.json" if target == "cpu_time_seconds" else "asr_exec.json"
        (out / name).write_text(json.dumps(document) + "\n")

    stft = joblib.load(Path(args.models) / "stft-execution_seconds-T1.joblib")
    (out / "stft_exec.json").write_text(json.dumps(export_linear(stft, ["analysis_interval_seconds"])) + "\n")

    load = [f"prom_{kind}_{window}s" for kind in ("api_requests", "stft_arrivals", "asr_arrivals")
            for window in (10, 30, 60)] + ["stft_pending", "asr_pending"]
    game = ["game_active_rooms_60s", "game_active_players_60s", "game_rooms_without_analysis_60s",
            "stage_created_rises_10s", "stage_joined_rises_10s", "stage_evidence_rises_10s",
            "stage_analysis_rises_10s", "stage_conclusion_rises_10s", "stage_revealed_rises_10s",
            "metric_evidence_access_10s", "metric_clue_share_10s", "metric_role_select_10s",
            "metric_report_share_10s", "metric_conclusion_10s"]
    index = {}
    for kind in ("asr_arrivals", "stft_arrivals"):
        for name in ("B1", "B3"):
            model = joblib.load(Path(args.models) / f"{kind}_future_60s-{name}.joblib")
            columns = load + game if name == "B3" else load
            document = export_trees(model, columns)
            filename = f"{kind}_{name}.json"
            (out / filename).write_text(json.dumps(document, separators=(",", ":")) + "\n")
            index[f"{kind}:{name}"] = {"file": filename, "features": columns}
    (out / "forecast_index.json").write_text(json.dumps(index, indent=2) + "\n")
    print(json.dumps({"written": sorted(p.name for p in out.glob("*.json"))}))


if __name__ == "__main__":
    main()
