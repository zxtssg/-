"""Feature ablation for the frozen ISD weak-event temporal ranker.
Uses only the existing train/validation feature cache; never opens test audio.
"""
from pathlib import Path
import json
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "experiments" / "adaptive_study"
IN = ART / "isd_weak_train_validation.json"
OUT = ART / "isd_weak_ablation_results.json"
SHAPES = ("tone", "pulse_train", "chirp")
CONDITIONS = ("none", "left_055", "right_055")
ALPHA = 0.001


def fit(rows, keep, names):
    x_rows, y_rows = [], []
    for row in rows:
        if row["split"] != "train":
            continue
        x_rows.extend([[feature[j] for j in keep] for feature in row["features"]])
        y_rows.extend(row["labels"])
    x = np.asarray(x_rows, dtype=float)
    y = np.asarray(y_rows, dtype=float)
    if not len(x) or len(set(y)) != 2:
        raise ValueError("training split needs positive and negative candidates")
    mean = x.mean(axis=0)
    scale = x.std(axis=0)
    scale[scale < 1e-8] = 1.0
    z = (x - mean) / scale
    weights = np.where(y == 1, 0.5 / max(1, int(y.sum())), 0.5 / max(1, int((y == 0).sum())))

    def objective(v):
        logits = z @ v[:-1] + v[-1]
        residual = weights * (expit(logits) - y)
        loss = float(np.sum(weights * (np.logaddexp(0, logits) - y * logits)) + 0.5 * ALPHA * np.dot(v[:-1], v[:-1]))
        grad = np.r_[z.T @ residual + ALPHA * v[:-1], residual.sum()]
        return loss, grad

    opt = minimize(objective, np.zeros(x.shape[1] + 1), jac=True, method="L-BFGS-B", options={"maxiter": 700, "ftol": 1e-10})
    if not opt.success:
        raise RuntimeError(opt.message)
    return {"features": [names[j] for j in keep], "indices": list(keep), "mean": mean.tolist(), "scale": scale.tolist(), "weights": opt.x[:-1].tolist(), "bias": float(opt.x[-1]), "alpha": ALPHA, "training_candidate_count": len(y), "training_positive_count": int(y.sum())}


def score(row, model):
    if not row["features"]:
        return []
    indices = model.get("indices", list(range(len(model["mean"]))))
    x = np.asarray(row["features"], dtype=float)[:, indices]
    return expit(((x - np.asarray(model["mean"])) / np.asarray(model["scale"])) @ np.asarray(model["weights"]) + model["bias"]).tolist()


def evaluate(rows, model, cut, baseline_cut):
    out = {}
    for condition in CONDITIONS:
        out[condition] = {}
        for shape in (*SHAPES, "background"):
            group = [q for q in rows if q["split"] == "validation" and q["condition"] == condition and q["shape"] == shape]
            hits = pool_hits = top3_hits = alerts = 0
            for row in group:
                scores = row["base_scores"] if model is None else score(row, model)
                indexes = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:3]
                above = [i for i in indexes if scores[i] > (baseline_cut if model is None else cut)]
                if shape == "background":
                    alerts += bool(above)
                else:
                    pool_hits += any(row["labels"])
                    top3_hits += any(row["labels"][i] for i in indexes)
                    hits += any(row["labels"][i] for i in above)
            out[condition][shape] = {"cases": len(group), "pool_hits": pool_hits, "top3_hits": top3_hits, "final_hits": hits, "background_alerts": alerts}
    return out


def choose_threshold(rows, model, budget):
    validation_background = [q for q in rows if q["split"] == "validation" and q["shape"] == "background"]
    candidates = sorted({float(s) for q in validation_background for s in score(q, model)}) + [1.1]
    trials = []
    for cut in candidates:
        result = evaluate(rows, model, cut, 0.0)
        if all(result[c]["background"]["background_alerts"] <= budget[c] for c in CONDITIONS):
            hits = sum(result[c][shape]["final_hits"] for c in CONDITIONS for shape in SHAPES)
            alerts = sum(result[c]["background"]["background_alerts"] for c in CONDITIONS)
            trials.append((hits, -alerts, cut, result))
    if not trials:
        raise RuntimeError("no threshold satisfies the validation background budget")
    hits, neg_alerts, cut, result = max(trials, key=lambda t: t[:3])
    return cut, result


def main():
    report = json.loads(IN.read_text(encoding="utf-8"))
    rows = report["details"]
    names = report["temporal_model"]["features"]
    index = {name: i for i, name in enumerate(names)}
    budget = report["threshold_background_budget_per_condition"]
    baseline = evaluate(rows, None, report["baseline_threshold"], report["baseline_threshold"])
    full = evaluate(rows, report["temporal_model"], report["temporal_threshold"], report["baseline_threshold"])
    if full != report["temporal_validation"]:
        raise AssertionError("full-model replay differs from recorded validation metrics")
    variants = {"full_three_temporal_features": {"features": names, "alpha": report["chosen_alpha"], "threshold": report["temporal_threshold"], "validation": full}}
    ablations = {
        "without_frequency_slope": [name for name in names if name != "frequency_slope"],
        "without_frequency_trend_strength": [name for name in names if name != "frequency_trend_strength"],
        "without_slope_and_trend": [name for name in names if name not in ("frequency_slope", "frequency_trend_strength")],
    }
    for label, kept_names in ablations.items():
        keep = [index[name] for name in kept_names]
        model = fit(rows, keep, names)
        cut, validation = choose_threshold(rows, model, budget)
        variants[label] = {"features": model["features"], "alpha": ALPHA, "threshold": cut, "validation": validation, "model": {k: v for k, v in model.items() if k != "indices"}}
    result = {
        "note": "Ablation uses only cached training/validation feature rows. The 18 held-out recordings and holdout result file were not read. Alpha is fixed at the previously selected 0.001 to isolate feature removal; each ablation threshold is selected on validation under the baseline background-alert budget.",
        "train_validation_cases": len(rows),
        "split_source_groups": report["source_groups"],
        "validation_background_budget_per_condition": budget,
        "baseline_validation": baseline,
        "variants": variants,
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("ABLATION_OK", len(rows), "train/validation cases; holdout audio not opened; fixed alpha", ALPHA)
    for name, variant in variants.items():
        val = variant["validation"]
        total = sum(val[c][shape]["final_hits"] for c in CONDITIONS for shape in SHAPES)
        bg = [val[c]["background"]["background_alerts"] for c in CONDITIONS]
        counts = {shape: sum(val[c][shape]["final_hits"] for c in CONDITIONS) for shape in SHAPES}
        print(name, "threshold", variant["threshold"], "hits", counts, "total", total, "background", bg)


if __name__ == "__main__":
    main()
