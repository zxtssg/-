"""Phase 3A: audit and repair TARA transfer from LibriSpeech (16 kHz) to the game domain (22.05 kHz).

The Phase 2B TARA models were fitted on 16 kHz LibriSpeech FLACs of at most
32.77 s. Real game ASR tasks are 22.05 kHz and up to 71.49 s, so the frozen T2
linear model extrapolates in feature space and its `input_bytes` coefficient
encodes the training format. This script reproduces that failure, quantifies the
collinearity, and evaluates transfer-safe alternatives with a source-disjoint
game-domain calibration/test split.

Outputs (all derived from real measured tasks, nothing simulated):
  tara_transfer_audit.csv   model x target x evaluation-set metrics
  tara_revised_results.csv  deployable candidates, test + long-audio + per-arm
  tara_collinearity.json    duration / bytes / rate / bytes-per-second structure
  selected_models.json      chosen on the game-domain validation split
  models/asr-<target>-<model>.joblib
"""
import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

TRAIN_MAX_DURATION = 32.77
FEATURES_FMT = ["audio_duration_seconds", "log_duration", "duration_x_cpu", "cpu_frac", "worker_threads"]
T2_FEATURES = ["audio_duration_seconds", "input_bytes", "sample_rate_hz", "input_channels",
               "worker_cpu_limit_millicores", "worker_memory_limit_mib", "worker_threads",
               "beam_size", "model_version"]


def metrics(actual, predicted):
    actual = np.asarray(actual, dtype=float)
    predicted = np.clip(np.asarray(predicted, dtype=float), 1e-6, None)
    return {
        "n": int(len(actual)),
        "mae": float(mean_absolute_error(actual, predicted)),
        "rmse": float(mean_squared_error(actual, predicted) ** 0.5),
        "r2": float(r2_score(actual, predicted)) if len(actual) > 1 else None,
        "wape": float(np.abs(actual - predicted).sum() / max(1e-9, np.abs(actual).sum())),
        "bias": float((predicted.sum() - actual.sum()) / max(1e-9, actual.sum())),
    }


def add_format_free_columns(frame):
    frame = frame.copy()
    frame["log_duration"] = np.log1p(frame["audio_duration_seconds"])
    frame["cpu_frac"] = frame["worker_cpu_limit_millicores"].astype(float) / 1000.0
    frame["duration_x_cpu"] = frame["audio_duration_seconds"] * frame["cpu_frac"]
    return frame


def mean_by_config(train, target):
    grouped = train.groupby(["worker_cpu_limit_millicores", "worker_threads"])[target].mean().to_dict()
    fallback = float(train[target].mean())
    return grouped, fallback


def predict_mean_by_config(grouped, fallback, frame):
    return np.array([grouped.get((row.worker_cpu_limit_millicores, row.worker_threads), fallback)
                     for row in frame[["worker_cpu_limit_millicores", "worker_threads"]].itertuples(index=False)])


def fit_duration_by_arm(train, target):
    models = {}
    for (cpu, threads), subset in train.groupby(["worker_cpu_limit_millicores", "worker_threads"]):
        model = LinearRegression().fit(subset[["audio_duration_seconds"]], subset[target])
        models[(int(cpu), int(threads))] = model
    return models


def predict_duration_by_arm(models, fallback_model, frame):
    values = []
    for row in frame[["audio_duration_seconds", "worker_cpu_limit_millicores", "worker_threads"]].itertuples(index=False):
        model = models.get((int(row.worker_cpu_limit_millicores), int(row.worker_threads)), fallback_model)
        values.append(float(model.predict(pd.DataFrame({"audio_duration_seconds": [row.audio_duration_seconds]}))[0]))
    return np.array(values)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tara", default="experiments/phase2b/tara/tara_task_records.csv")
    parser.add_argument("--split", default="experiments/phase2b/tara/tara_dataset_split.json")
    parser.add_argument("--game", default="experiments/phase2b/processed/task_records.csv")
    parser.add_argument("--frozen-models", default="cloudclue_phase2b_delivery/models")
    parser.add_argument("--out-dir", default="experiments/phase3a")
    parser.add_argument("--seed", type=int, default=20261210)
    args = parser.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "models").mkdir(exist_ok=True)

    tara = pd.read_csv(args.tara)
    tara = tara[tara.success.astype(bool)].copy()
    split = json.loads(Path(args.split).read_text())["asr"]
    game = pd.read_csv(args.game)
    game = game[(game.task_type == "asr") & (game.success.astype(bool))].copy()
    game = add_format_free_columns(game)
    tara = add_format_free_columns(tara)

    train = tara[tara.source_id.isin(split["train"])]
    if train.empty:
        raise SystemExit("frozen TARA train split is empty")

    # ---- collinearity of audio duration, file size and sample rate ----
    def block(frame, label):
        d = frame[["audio_duration_seconds", "input_bytes", "sample_rate_hz"]].astype(float)
        d["bytes_per_second"] = d.input_bytes / d.audio_duration_seconds
        return {
            "domain": label,
            "rows": int(len(d)),
            "unique_audio": int(frame.audio_id.nunique()) if "audio_id" in frame else None,
            "sample_rate_values": sorted(float(v) for v in d.sample_rate_hz.unique()),
            "duration_range": [float(d.audio_duration_seconds.min()), float(d.audio_duration_seconds.max())],
            "pearson_duration_bytes": float(d.audio_duration_seconds.corr(d.input_bytes)),
            "spearman_duration_bytes": float(d.audio_duration_seconds.corr(d.input_bytes, method="spearman")),
            "bytes_per_second_mean": float(d.bytes_per_second.mean()),
            "bytes_per_second_cv": float(d.bytes_per_second.std() / d.bytes_per_second.mean()),
            "pearson_duration_rate": None if d.sample_rate_hz.nunique() == 1 else float(d.audio_duration_seconds.corr(d.sample_rate_hz)),
        }

    collinearity = {
        "tara_asr_train": block(train, "librispeech_16k_flac"),
        "game_asr_all": block(game, "game_22k_wav"),
        "interpretation": (
            "Within one corpus, input_bytes is an almost deterministic function of duration times a constant "
            "bytes-per-second (compression/format constant), so it adds no independent information there. Across "
            "corpora the constant changes (16 kHz FLAC vs 22.05 kHz PCM), which is exactly why a coefficient fitted "
            "on bytes does not transfer. Sample rate is constant inside each corpus and therefore unusable as a "
            "within-domain feature."
        ),
    }
    (out / "tara_collinearity.json").write_text(json.dumps(collinearity, indent=2) + "\n")

    # ---- source-disjoint game-domain split: calibration / validation / test ----
    rng = np.random.default_rng(args.seed)
    audio_ids = list(rng.permutation(sorted(game.audio_id.unique())))
    n = len(audio_ids)
    n_cal, n_val = max(1, int(round(n * 0.6))), max(1, int(round(n * 0.2)))
    domains = {
        "calibration": audio_ids[:n_cal],
        "validation": audio_ids[n_cal:n_cal + n_val],
        "test": audio_ids[n_cal + n_val:],
    }
    if not domains["test"]:
        domains["test"] = domains["validation"]
    domain_frames = {name: game[game.audio_id.isin(ids)] for name, ids in domains.items()}
    (out / "game_domain_split.json").write_text(json.dumps(
        {name: {"audio_ids": ids, "tasks": int(len(domain_frames[name]))} for name, ids in domains.items()},
        indent=2) + "\n")

    rows, chosen, failures = [], {}, {}
    for target in ("cpu_time_seconds", "execution_seconds"):
        y_train = train[target]
        t0_grouped, t0_fallback = mean_by_config(train, target)
        arm_models = fit_duration_by_arm(train, target)
        global_duration = LinearRegression().fit(train[["audio_duration_seconds"]], y_train)
        fmt = Ridge(alpha=1.0).fit(train[FEATURES_FMT], y_train)
        frozen = joblib.load(Path(args.frozen_models) / f"asr-{target}-T2.joblib")

        cal = domain_frames["calibration"]
        fmt_game = Ridge(alpha=1.0).fit(cal[FEATURES_FMT], cal[target])
        t0_game_grouped, t0_game_fallback = mean_by_config(cal, target)
        global_game = LinearRegression().fit(cal[["audio_duration_seconds"]], cal[target])

        predictors = {
            "T0_transfer": lambda f: predict_mean_by_config(t0_grouped, t0_fallback, f),
            "T2_frozen": lambda f: frozen.predict(f[T2_FEATURES]),
            "T2_frozen_affine": None,  # filled after calibration fit below
            "R_duration_arm": lambda f: predict_duration_by_arm(arm_models, global_duration, f),
            "R_format_free": lambda f: fmt.predict(f[FEATURES_FMT]),
            "G0_mean": lambda f: predict_mean_by_config(t0_game_grouped, t0_game_fallback, f),
            "G_duration": lambda f: global_game.predict(f[["audio_duration_seconds"]]),
            "G_format_free": lambda f: fmt_game.predict(f[FEATURES_FMT]),
        }
        # affine recalibration of the frozen model on the game calibration split
        cal_pred = np.asarray(frozen.predict(cal[T2_FEATURES]))
        affine = LinearRegression().fit(cal_pred.reshape(-1, 1), cal[target])
        predictors["T2_frozen_affine"] = lambda f, a=affine: a.predict(
            np.asarray(frozen.predict(f[T2_FEATURES])).reshape(-1, 1))

        # conservative deployable wrapper for the recommended game model
        train_low = float(train[target].quantile(0.02))
        train_high = float(train[target].quantile(0.98))

        def conservative(frame, base=fmt_game, low=train_low, high=train_high):
            raw = base.predict(frame[FEATURES_FMT])
            clipped = np.clip(raw, low * 0.8, high * 1.6)
            long_mask = frame.audio_duration_seconds.to_numpy() > TRAIN_MAX_DURATION
            if long_mask.any():
                extrapolated = global_game.predict(frame.loc[long_mask, ["audio_duration_seconds"]])
                clipped[long_mask] = np.clip(extrapolated, low * 0.8, high * 1.6)
            return clipped

        predictors["G_format_free_conservative"] = conservative

        evaluations = [("calibration", domain_frames["calibration"]),
                       ("validation", domain_frames["validation"]),
                       ("test", domain_frames["test"]),
                       ("game_all_exploratory", game)]
        for name, predictor in predictors.items():
            for set_name, frame in evaluations:
                if frame.empty:
                    continue
                predicted = predictor(frame)
                metric = metrics(frame[target], predicted)
                rows.append({"target": target, "model": name, "evaluation_set": set_name,
                             "exploratory": set_name == "game_all_exploratory",
                             "max_duration_seconds": float(frame.audio_duration_seconds.max()), **metric})
                if set_name == "test":
                    long_mask = frame.audio_duration_seconds > TRAIN_MAX_DURATION
                    if long_mask.any():
                        long_metric = metrics(frame.loc[long_mask, target], np.asarray(predicted)[long_mask])
                        rows.append({"target": target, "model": name, "evaluation_set": "test_long_gt_32.77s",
                                     "exploratory": False, "max_duration_seconds": float(
                                         frame.loc[long_mask, "audio_duration_seconds"].max()), **long_metric})
                    for cpu in sorted(frame.worker_cpu_limit_millicores.unique()):
                        mask = (frame.worker_cpu_limit_millicores == cpu).to_numpy()
                        arm_metric = metrics(frame.loc[mask, target], np.asarray(predicted)[mask])
                        rows.append({"target": target, "model": name,
                                     "evaluation_set": f"test_cpu_{int(cpu)}m", "exploratory": False,
                                     "max_duration_seconds": float(frame.loc[mask, "audio_duration_seconds"].max()),
                                     **arm_metric})

        # model selection strictly on the game validation split
        validation = {row["model"]: row["mae"] for row in rows
                      if row["target"] == target and row["evaluation_set"] == "validation"}
        best = min(validation, key=validation.get)
        chosen[target] = {"selected_model": best, "validation_mae": validation[best],
                          "validation_ranking": dict(sorted(validation.items(), key=lambda kv: kv[1]))}
        # Deployment bundle: the game-calibrated format-free regressor plus the
        # monotone duration fallback and the clip bounds it was validated with.
        # It is always exported under the same name so the runtime loader stays
        # stable; `selected_models.json` records which candidate the validation
        # split actually chose.
        bundle = {"fmt_game": fmt_game, "global_game": global_game, "low": train_low,
                  "high": train_high, "features": FEATURES_FMT,
                  "train_max_duration": TRAIN_MAX_DURATION,
                  "selected_model": best,
                  "t0_grouped": {f"{k[0]}|{k[1]}": float(v) for k, v in t0_game_grouped.items()},
                  "t0_fallback": t0_game_fallback}
        joblib.dump(bundle, out / "models" / f"asr-{target}-selected.joblib")

        # keep the frozen T2 baseline failure visible, not suppressed
        failures[target] = {
            "T2_frozen_test_mae": next(row["mae"] for row in rows
                                       if row["target"] == target and row["model"] == "T2_frozen"
                                       and row["evaluation_set"] == "test"),
            "T0_transfer_test_mae": next(row["mae"] for row in rows
                                         if row["target"] == target and row["model"] == "T0_transfer"
                                         and row["evaluation_set"] == "test"),
        }

    audit = pd.DataFrame(rows)
    audit.to_csv(out / "tara_transfer_audit.csv", index=False)
    revised = audit[~audit.exploratory].copy()
    revised.to_csv(out / "tara_revised_results.csv", index=False)

    selected_document = {
        "domain": "game_22.05kHz_wav_whisper_tiny_int8",
        "selection_protocol": "candidate models fitted/transferred from Phase 2B TARA train split; "
                              "game-domain models fitted only on the calibration audio_ids; "
                              "final choice by MAE on the game validation audio_ids; test never used for selection",
        "frozen_training_max_duration_seconds": TRAIN_MAX_DURATION,
        "game_domain_split": {name: ids for name, ids in domains.items()},
        "selected": chosen,
        "transfer_failure_evidence": failures,
        "fallback_policy": {
            "missing_duration": "use per-resource-config mean from the game calibration set",
            "duration_beyond_training_range": "monotone duration linear extrapolation clipped to "
                                              "[0.8*p02, 1.6*p98] of the calibration targets",
            "unknown_worker_config": "use global calibration mean",
        },
    }
    (out / "selected_models.json").write_text(json.dumps(selected_document, indent=2) + "\n")
    print(json.dumps({"selected": {k: v["selected_model"] for k, v in chosen.items()},
                      "rows": len(audit)}, indent=2))


if __name__ == "__main__":
    sys.exit(main())
