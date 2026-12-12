"""Grouped BALP baselines; refuses to call a smaller pilot a formal result."""
import argparse
import json
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, precision_recall_fscore_support

TARGETS = [f"{kind}_future_{horizon}s" for kind in ("api_requests", "stft_arrivals", "asr_arrivals")
           for horizon in (30, 60)]
LOAD = [f"prom_{kind}_{window}s" for kind in ("api_requests", "stft_arrivals", "asr_arrivals")
        for window in (10, 30, 60)] + ["stft_pending", "asr_pending"]
GAME = ["game_active_rooms_60s", "game_active_players_60s", "game_rooms_without_analysis_60s",
        "stage_created_rises_10s", "stage_joined_rises_10s", "stage_evidence_rises_10s",
        "stage_analysis_rises_10s", "stage_conclusion_rises_10s", "stage_revealed_rises_10s",
        "metric_evidence_access_10s", "metric_clue_share_10s",
        "metric_role_select_10s", "metric_report_share_10s", "metric_conclusion_10s"]


def enrich(frame):
    frame = frame.sort_values("timestamp").copy()
    sample_times = pd.to_datetime(frame["timestamp"], utc=True)
    sample_gap = sample_times.diff().dt.total_seconds()
    # Raw stage gauges use a 15-minute active-room window and retain rooms from
    # prior runs. Positive changes from successive *global* scrapes are
    # controller-computable, without relying on experiment boundary metadata.
    for stage in ("created", "joined", "evidence", "analysis", "conclusion", "revealed"):
        source = f"stage_{stage}"
        frame[f"{source}_rises_10s"] = frame[source].diff().where(sample_gap <= 20, 0).fillna(0).clip(lower=0)
    timed = frame.set_index(sample_times)
    for kind in ("api_requests", "stft_arrivals", "asr_arrivals"):
        for window in (30, 60):
            frame[f"prom_{kind}_{window}s"] = timed[f"prom_{kind}_10s"].rolling(f"{window}s", min_periods=1).sum().to_numpy()
    return frame


def split_runs(manifest, seed):
    rng = np.random.default_rng(seed)
    by_scene = {}
    for run in manifest["runs"]:
        by_scene.setdefault(run["scenario"], []).append(run["experiment_id"])
    if len(by_scene) != 4 or any(len(set(v)) < 6 for v in by_scene.values()):
        raise ValueError("Formal BALP requires at least six independent runs per scenario")
    split = {"train": [], "validation": [], "test": []}
    for scene, runs in sorted(by_scene.items()):
        runs = list(rng.permutation(sorted(set(runs))))
        split["train"].extend(runs[:-2])
        split["validation"].append(runs[-2])
        split["test"].append(runs[-1])
    return split


def scores(y, pred):
    pred = np.maximum(0, pred)
    return {"mae": mean_absolute_error(y, pred), "rmse": mean_squared_error(y, pred) ** .5,
            "wape": np.abs(y - pred).sum() / max(1, np.abs(y).sum())}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--seed", type=int, default=20261210)
    args = p.parse_args()
    source, out = Path(args.data_dir), Path(args.out_dir)
    manifest = json.loads((source / "experiment_manifest.json").read_text(encoding="utf-8"))
    split = split_runs(manifest, args.seed)
    frame = enrich(pd.read_csv(source / "workload_timeseries.csv")).merge(
        pd.read_csv(source / "workload_labels.csv"), on=["experiment_id", "timestamp"], validate="one_to_one")
    missing = [col for col in LOAD + GAME + TARGETS if col not in frame or frame[col].isna().any()]
    if missing: raise ValueError(f"Missing model fields: {missing}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "models").mkdir(exist_ok=True)
    (out / "predictions").mkdir(exist_ok=True)
    (out / "dataset_split.json").write_text(json.dumps(split, indent=2) + "\n")
    index = {part: frame["experiment_id"].isin(runs) for part, runs in split.items()}
    results, warnings, importance, unseen = [], [], [], []
    for target in TARGETS:
        horizon = 30 if "30s" in target else 60
        kind = target.split("_future_")[0]
        history = f"prom_{kind}_60s"
        burst_threshold = max(1.0, float(np.quantile(frame.loc[index["train"], target], .9)))
        for name, columns in (("B0", []), ("B1", LOAD), ("B2", GAME), ("B3", LOAD + GAME)):
            if name == "B0":
                predictions = frame[history].to_numpy() * horizon / 60
            else:
                # Same fixed validation budget for B1, B2 and B3.
                candidates = []
                for leaves in (7, 15):
                    model = lgb.LGBMRegressor(n_estimators=80, learning_rate=.05, num_leaves=leaves,
                                              max_depth=5, min_child_samples=8, random_state=args.seed,
                                              verbosity=-1, n_jobs=1)
                    model.fit(frame.loc[index["train"], columns], frame.loc[index["train"], target])
                    value = mean_absolute_error(frame.loc[index["validation"], target],
                                                np.maximum(0, model.predict(frame.loc[index["validation"], columns])))
                    candidates.append((value, leaves, model))
                _, leaves, model = min(candidates, key=lambda item: item[0])
                predictions = model.predict(frame[columns])
                joblib.dump(model, out / "models" / f"{target}-{name}.joblib")
                importance += [{"target": target, "model": name, "feature": col, "importance": float(gain)}
                               for col, gain in zip(columns, model.feature_importances_)]
            predictions = np.maximum(0, predictions)
            test = index["test"].to_numpy()
            for run in split["test"]:
                mask = (frame["experiment_id"] == run).to_numpy()
                metric = scores(frame.loc[mask, target].to_numpy(), predictions[mask])
                results.append({"target": target, "model": name, "experiment_id": run, **metric})
            actual_burst = frame.loc[test, target].to_numpy() >= burst_threshold
            predicted_burst = predictions[test] >= burst_threshold
            precision, recall, f1, _ = precision_recall_fscore_support(actual_burst, predicted_burst,
                                                                        average="binary", zero_division=0)
            lead = []
            for run_id in split["test"]:
                mask = (frame.experiment_id == run_id).to_numpy()
                actual_indices = np.flatnonzero(frame.loc[mask, target].to_numpy() >= burst_threshold)
                predicted_indices = np.flatnonzero(predictions[mask] >= burst_threshold)
                if len(actual_indices) and len(predicted_indices):
                    times = pd.to_datetime(frame.loc[mask, "timestamp"].to_numpy())
                    lead.append((times[actual_indices[0]] - times[predicted_indices[0]]).total_seconds())
            warnings.append({"target": target, "model": name, "threshold_train_p90": burst_threshold,
                             "precision": precision, "recall": recall, "f1": f1,
                             "first_warning_lead_seconds_median": float(np.median(lead)) if lead else None,
                             "high_load_mae": mean_absolute_error(frame.loc[test, target].to_numpy()[actual_burst],
                                 predictions[test][actual_burst]) if actual_burst.any() else None})
            pd.DataFrame({"experiment_id": frame.loc[test, "experiment_id"],
                          "timestamp": frame.loc[test, "timestamp"], "target": target,
                          "model": name, "actual": frame.loc[test, target], "predicted": predictions[test]}).to_csv(
                              out / "predictions" / f"{target}-{name}.csv", index=False)
    pd.DataFrame(results).to_csv(out / "balp_results.csv", index=False)
    difference_rows = []
    rng = np.random.default_rng(args.seed + 1)
    for target in TARGETS:
        one = {row["experiment_id"]: row["mae"] for row in results
               if row["target"] == target and row["model"] == "B1"}
        three = {row["experiment_id"]: row["mae"] for row in results
                 if row["target"] == target and row["model"] == "B3"}
        differences = np.array([one[run] - three[run] for run in sorted(one)])
        resampled = rng.choice(differences, size=(1000, len(differences)), replace=True).mean(axis=1)
        difference_rows.append({"target": target, "test_runs": len(differences),
                                "mean_mae_improvement_B1_minus_B3": differences.mean(),
                                "bootstrap_ci_low": np.quantile(resampled, .025),
                                "bootstrap_ci_high": np.quantile(resampled, .975)})
    pd.DataFrame(difference_rows).to_csv(out / "balp_uncertainty.csv", index=False)
    pd.DataFrame(warnings).to_csv(out / "burst_prediction_results.csv", index=False)
    pd.DataFrame(importance).to_csv(out / "feature_importance.csv", index=False)
    # Leave one scenario entirely unseen during fitting and validation.
    scenarios = {run["experiment_id"]: run["scenario"] for run in manifest["runs"]}
    for held_out in sorted(set(scenarios.values())):
        other = [run for run in manifest["runs"] if run["scenario"] != held_out]
        validation_ids = {sorted(run["experiment_id"] for run in other if run["scenario"] == scene)[-1]
                          for scene in sorted({run["scenario"] for run in other})}
        train_ids = {run["experiment_id"] for run in other} - validation_ids
        test_ids = {run["experiment_id"] for run in manifest["runs"] if run["scenario"] == held_out}
        train_mask = frame.experiment_id.isin(train_ids)
        val_mask = frame.experiment_id.isin(validation_ids)
        for target in TARGETS:
            for name, columns in (("B1", LOAD), ("B3", LOAD + GAME)):
                choices = []
                for leaves in (7, 15):
                    model = lgb.LGBMRegressor(n_estimators=80, learning_rate=.05, num_leaves=leaves,
                                              max_depth=5, min_child_samples=8, random_state=args.seed,
                                              verbosity=-1, n_jobs=1)
                    model.fit(frame.loc[train_mask, columns], frame.loc[train_mask, target])
                    value = mean_absolute_error(frame.loc[val_mask, target],
                        np.maximum(0, model.predict(frame.loc[val_mask, columns])))
                    choices.append((value, leaves, model))
                model = min(choices, key=lambda item: item[0])[2]
                for run_id in sorted(test_ids):
                    mask = frame.experiment_id == run_id
                    metric = scores(frame.loc[mask, target].to_numpy(), model.predict(frame.loc[mask, columns]))
                    unseen.append({"held_out_scenario": held_out, "experiment_id": run_id,
                                   "target": target, "model": name, **metric})
    pd.DataFrame(unseen).to_csv(out / "unseen_scenario_results.csv", index=False)
    print(json.dumps({"test_runs": split["test"], "results": len(results)}))


if __name__ == "__main__":
    main()
