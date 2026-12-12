"""TARA cost baselines with source-disjoint train/validation/test sets."""
import argparse
import json
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder


def evaluate(actual, predicted):
    predicted = np.maximum(0, np.asarray(predicted))
    return {"mae": mean_absolute_error(actual, predicted),
            "rmse": mean_squared_error(actual, predicted) ** .5,
            "r2": r2_score(actual, predicted) if len(actual) > 1 else None,
            "wape": abs(actual - predicted).sum() / max(1e-9, abs(actual).sum()),
            "total_bias": (predicted.sum() - actual.sum()) / max(1e-9, actual.sum())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--task-file", default="task_records.csv")
    parser.add_argument("--seed", type=int, default=20261210)
    args = parser.parse_args()
    source, out = Path(args.data_dir), Path(args.out_dir)
    data = pd.read_csv(source / args.task_file)
    data = data[data["success"] == True].copy()  # noqa: E712
    if "source_id" not in data:
        raise ValueError("source_id required: original and cropped/resampled variants must share it")
    requirements = {"asr": 40, "stft": 10}
    skipped = {kind: f"{data[data.task_type == kind].source_id.nunique()} independent sources; need {count}"
               for kind, count in requirements.items()
               if data[data.task_type == kind].source_id.nunique() < count}
    eligible = [kind for kind in requirements if kind not in skipped]
    if not eligible:
        raise ValueError(f"No task type has enough independent sources: {skipped}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "models").mkdir(exist_ok=True)
    (out / "predictions").mkdir(exist_ok=True)
    rng = np.random.default_rng(args.seed)
    split, results, predictions, subgroup = {}, [], [], []
    (out / "tara_skipped.json").write_text(json.dumps(skipped, indent=2) + "\n")
    for kind in eligible:
        frame = data[data.task_type == kind].copy()
        groups = list(rng.permutation(sorted(frame.source_id.unique())))
        ntrain, nval = int(len(groups) * .7), max(1, int(len(groups) * .15))
        split[kind] = {"train": groups[:ntrain], "validation": groups[ntrain:ntrain+nval],
                       "test": groups[ntrain+nval:]}
        masks = {part: frame.source_id.isin(values) for part, values in split[kind].items()}
        length = "audio_duration_seconds" if kind == "asr" else "analysis_interval_seconds"
        if kind == "stft":
            frame[length] = frame.analysis_end_seconds - frame.analysis_start_seconds
        base_cols = [length]
        multi_cols = [length, "input_bytes", "sample_rate_hz", "input_channels",
                      "worker_cpu_limit_millicores", "worker_memory_limit_mib", "worker_threads"]
        if kind == "stft": multi_cols += ["n_fft", "hop_length", "analysis_method"]
        else: multi_cols += ["beam_size", "model_version"]
        if frame[multi_cols + ["cpu_time_seconds", "execution_seconds"]].isna().any().any():
            raise ValueError(f"{kind}: missing feature or target")
        categorical = [col for col in ("analysis_method", "model_version") if col in multi_cols]
        encoder = ColumnTransformer([("categorical", OneHotEncoder(handle_unknown="ignore"), categorical)],
                                    remainder="passthrough")
        for target in ("cpu_time_seconds", "execution_seconds"):
            y = frame[target]
            # T0 uses only same-resource training rows; unseen configurations fall back to train mean.
            config = ["worker_cpu_limit_millicores", "worker_threads"]
            means = frame.loc[masks["train"]].groupby(config)[target].mean().to_dict()
            fallback = y[masks["train"]].mean()
            (out / "models" / f"{kind}-{target}-T0.json").write_text(json.dumps({
                "fallback_mean": float(fallback),
                "by_resource_config": [
                    {"worker_cpu_limit_millicores": int(cpu), "worker_threads": int(threads),
                     "mean": float(value)} for (cpu, threads), value in sorted(means.items())
                ]}, indent=2) + "\n")
            t0 = np.array([means.get(tuple(row), fallback) for row in frame[config].itertuples(index=False, name=None)])
            fitted = {"T0": t0}
            linear1 = LinearRegression().fit(frame.loc[masks["train"], base_cols], y[masks["train"]])
            fitted["T1"] = linear1.predict(frame[base_cols])
            joblib.dump(linear1, out / "models" / f"{kind}-{target}-T1.joblib")
            linear2 = Pipeline([("encode", encoder), ("model", LinearRegression())])
            linear2.fit(frame.loc[masks["train"], multi_cols], y[masks["train"]])
            fitted["T2"] = linear2.predict(frame[multi_cols])
            joblib.dump(linear2, out / "models" / f"{kind}-{target}-T2.joblib")
            encoded = pd.get_dummies(frame[multi_cols], columns=categorical, dtype=float)
            candidates = []
            for leaves in (7, 15):
                model = lgb.LGBMRegressor(n_estimators=80, learning_rate=.05, num_leaves=leaves,
                                          max_depth=5, min_child_samples=5, random_state=args.seed,
                                          verbosity=-1, n_jobs=1)
                model.fit(encoded.loc[masks["train"]], y[masks["train"]])
                val = mean_absolute_error(y[masks["validation"]],
                                          np.maximum(0, model.predict(encoded.loc[masks["validation"]])))
                candidates.append((val, leaves, model))
            _, _, model = min(candidates, key=lambda item: item[0])
            fitted["T3"] = model.predict(encoded)
            joblib.dump(model, out / "models" / f"{kind}-{target}-T3.joblib")
            for name, values in fitted.items():
                for part in ("validation", "test"):
                    mask = masks[part].to_numpy()
                    metric = evaluate(y.to_numpy()[mask], values[mask])
                    results.append({"task_type": kind, "target": target, "model": name,
                                    "split": part, **metric})
                test_mask = masks["test"].to_numpy()
                for config in sorted(frame.loc[masks["test"], "worker_cpu_limit_millicores"].unique()):
                    mask_config = test_mask & (frame.worker_cpu_limit_millicores.to_numpy() == config)
                    subgroup.append({"task_type": kind, "target": target, "model": name,
                                     "subgroup": f"cpu_{int(config)}m",
                                     "n": int(mask_config.sum()),
                                     **evaluate(y.to_numpy()[mask_config], values[mask_config])})
                long_cutoff = frame.loc[masks["train"], length].quantile(.75)
                mask_long = test_mask & (frame[length].to_numpy() >= long_cutoff)
                if mask_long.any():
                    subgroup.append({"task_type": kind, "target": target, "model": name,
                                     "subgroup": "long_audio_train_p75", "n": int(mask_long.sum()),
                                     **evaluate(y.to_numpy()[mask_long], values[mask_long])})
                mask = masks["test"].to_numpy()
                predictions.extend({"task_id": int(task_id), "source_id": source_id,
                                    "task_type": kind, "target": target, "model": name,
                                    "actual": float(actual), "predicted": float(max(0, predicted))}
                                   for task_id, source_id, actual, predicted in zip(
                                       frame.task_id.to_numpy()[mask], frame.source_id.to_numpy()[mask],
                                       y.to_numpy()[mask], values[mask]))
    (out / "tara_dataset_split.json").write_text(json.dumps(split, indent=2) + "\n")
    pd.DataFrame(results).to_csv(out / "tara_results.csv", index=False)
    pd.DataFrame(subgroup).to_csv(out / "tara_subgroup_results.csv", index=False)
    pd.DataFrame(predictions).to_csv(out / "predictions" / "tara_test.csv", index=False)
    uncertainty = []
    prediction_frame = pd.DataFrame(predictions)
    for (kind, target, name), subset in prediction_frame.groupby(["task_type", "target", "model"]):
        by_source = subset.assign(abs_error=(subset.actual - subset.predicted).abs()).groupby("source_id").abs_error.mean()
        samples = rng.choice(by_source.to_numpy(), size=(1000, len(by_source)), replace=True).mean(axis=1)
        uncertainty.append({"task_type": kind, "target": target, "model": name,
                            "test_sources": len(by_source), "source_mean_mae": float(by_source.mean()),
                            "bootstrap_ci_low": float(np.quantile(samples, .025)),
                            "bootstrap_ci_high": float(np.quantile(samples, .975))})
    pd.DataFrame(uncertainty).to_csv(out / "tara_uncertainty.csv", index=False)
    choices = {}
    for kind in eligible:
        for target in ("cpu_time_seconds", "execution_seconds"):
            candidates = [row for row in results if row["task_type"] == kind and
                          row["target"] == target and row["split"] == "validation"]
            best = min(candidates, key=lambda row: (row["mae"], ["T0", "T1", "T2", "T3"].index(row["model"])))
            choices[f"{kind}:{target}"] = {"selected_on_validation": best["model"],
                                            "validation_mae": best["mae"]}
    (out / "tara_selected_models.json").write_text(json.dumps(choices, indent=2) + "\n")
    print(json.dumps({"independent_sources": {kind: data[data.task_type == kind].source_id.nunique()
                                               for kind in requirements}, "result_rows": len(results)}))


if __name__ == "__main__":
    main()
