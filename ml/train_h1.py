"""Train and evaluate a forecast for Listen+ at the start of a recommendation."""

import argparse
import hashlib
import json
import platform
from pathlib import Path

import joblib
import numpy as np
import pyarrow.parquet as pq
import sklearn
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


BASE_FEATURES = ("prior_user_starts_30d", "prior_track_starts_30d", "seconds_since_user_start")
EXTRA_FEATURES = ("prior_user_starts_1d", "prior_active_bins_7d", "prior_user_organic_30d", "prior_track_starts_7d")
DERIVED_FEATURES = ("user_recent_fraction", "user_organic_fraction", "track_recent_fraction")
VALIDATION_START = 18_000_000
TEST_START = 22_100_000
C_VALUES = (0.1, 1.0, 10.0)
SEED = 20261204


def feature_sets(table):
    history = {name: table[name].to_numpy().astype(float) for name in BASE_FEATURES + EXTRA_FEATURES}
    pairs = zip(DERIVED_FEATURES, (("prior_user_starts_1d", "prior_user_starts_30d"),
                ("prior_user_organic_30d", "prior_user_starts_30d"),
                ("prior_track_starts_7d", "prior_track_starts_30d")), strict=True)
    for name, (numerator, denominator) in pairs:
        total = history[denominator]
        history[name] = np.divide(history[numerator], total, out=np.full_like(total, np.nan), where=total > 0)
    return history, {"base": BASE_FEATURES, "history": BASE_FEATURES + EXTRA_FEATURES + DERIVED_FEATURES}


def fit_candidates(family, features, target, train, validation):
    candidates = []
    if family == "logistic":
        for regularization in C_VALUES:
            model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                                  LogisticRegression(C=regularization, max_iter=500, random_state=SEED))
            model.fit(features[train], target[train])
            candidates.append((model, {"C": regularization}))
    else:
        from catboost import CatBoostClassifier

        for depth in (4, 6):
            model = CatBoostClassifier(depth=depth, iterations=320, learning_rate=.04, l2_leaf_reg=6,
                                       loss_function="Logloss", random_seed=SEED, thread_count=3,
                                       verbose=False, allow_writing_files=False)
            model.fit(features[train], target[train], eval_set=(features[validation], target[validation]),
                      early_stopping_rounds=40)
            candidates.append((model, {"depth": depth, "trees": model.tree_count_, "learning_rate": .04}))
    return candidates


def metrics(target, probability):
    buckets = np.minimum((probability * 10).astype(int), 9)
    calibration = []
    for bucket in np.unique(buckets):
        selected = buckets == bucket
        calibration.append({"n": int(selected.sum()), "mean_probability": float(probability[selected].mean()),
                            "observed_share": float(target[selected].mean())})
    return {
        "brier": brier_score_loss(target, probability), "average_precision": average_precision_score(target, probability),
        "roc_auc": roc_auc_score(target, probability), "log_loss": log_loss(target, probability),
        "calibration": calibration,
    }


def plot_calibration(results, destination):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9.6, 5.4), facecolor="#f3eee4")
    ax.set_facecolor("#f3eee4")
    ax.plot([0, 100], [0, 100], color="#796b5f", linestyle="--", label="Прогноз совпадает с фактом")
    baseline_pct = f"{results['baseline']['calibration'][0]['mean_probability'] * 100:.1f}".replace(".", ",")
    for key, name, color in (("baseline", f"Один прогноз всем: {baseline_pct}%", "#9b573a"),
                             ("logistic_history", "Логистическая регрессия", "#46638a"),
                             ("catboost_history", "CatBoost", "#4c5954")):
        if key not in results:
            continue
        rows = [row for row in results[key]["calibration"] if row["n"] >= 100]
        ax.plot([100 * r["mean_probability"] for r in rows], [100 * r["observed_share"] for r in rows],
                "o-", color=color, linewidth=2, markersize=6, label=name)
    ax.set(xlim=(0, 100), ylim=(0, 100), xlabel="Предсказанная доля Listen+, %", ylabel="Фактическая доля Listen+, %")
    ax.set_title("Как часто слушали больше половины трека", loc="left", fontweight="bold", pad=14)
    ax.grid(alpha=.2)
    ax.legend(loc="upper left", frameon=False)
    fig.text(.08, .016, "Базовый прогноз равен доле Listen+ в обучающих данных. Точка модели — группа от 100 похожих прогнозов.", fontsize=9, color="#5e5148")
    fig.tight_layout(rect=(0, .06, 1, 1))
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--skip-catboost", action="store_true", help="Run the linear comparison without CatBoost")
    args = parser.parse_args()
    table = pq.read_table(args.input)
    metadata = table.schema.metadata
    times = table["prediction_time_bin"].to_numpy()
    target = table["target"].to_numpy()
    columns, sets = feature_sets(table)
    train = times < VALIDATION_START
    validation = (times >= VALIDATION_START) & (times < TEST_START)
    test = times >= TEST_START
    if not all(mask.any() and len(np.unique(target[mask])) == 2 for mask in (train, validation)):
        raise ValueError("Train and validation must contain both target classes")

    # Rank candidates on validation before reading or scoring the test labels.
    prior = float(target[train].mean())
    validation_scores = {"baseline": [{"brier": brier_score_loss(target[validation], np.full(validation.sum(), prior))}]}
    winners = {}
    families = ("logistic",) if args.skip_catboost else ("logistic", "catboost")
    for family in families:
        for feature_set, names in sets.items():
            key = f"{family}_{feature_set}"
            x = np.column_stack([np.log1p(columns[name]) if family == "logistic" and name not in DERIVED_FEATURES
                                 else columns[name] for name in names])
            candidates = fit_candidates(family, x, target, train, validation)
            scores = [{**params, "brier": brier_score_loss(target[validation], model.predict_proba(x[validation])[:, 1])}
                      for model, params in candidates]
            validation_scores[key] = scores
            best = min(range(len(candidates)), key=lambda index: scores[index]["brier"])
            winners[key] = (candidates[best][0], names, x, scores[best])
    chosen = min(validation_scores, key=lambda key: min(row["brier"] for row in validation_scores[key]))
    # Sensitivity analysis, excluded from the model-selection decision above.
    if not args.skip_catboost:
        no_gap = tuple(name for name in sets["history"] if name != "seconds_since_user_start")
        x = np.column_stack([columns[name] for name in no_gap])
        candidates = fit_candidates("catboost", x, target, train, validation)
        scores = [{**params, "brier": brier_score_loss(target[validation], model.predict_proba(x[validation])[:, 1])}
                  for model, params in candidates]
        best = min(range(len(candidates)), key=lambda index: scores[index]["brier"])
        winners["catboost_no_gap_sensitivity"] = (candidates[best][0], no_gap, x, scores[best])
        validation_scores["catboost_no_gap_sensitivity"] = scores
    if not test.any() or len(np.unique(target[test])) != 2:
        raise ValueError("Test must contain both target classes")
    baseline = np.full(test.sum(), prior)
    predicted = {"baseline": baseline}
    predicted.update({key: model.predict_proba(x[test])[:, 1] for key, (model, _, x, _) in winners.items()})

    versions = {"python": platform.python_version(), "sklearn": sklearn.__version__, "numpy": np.__version__}
    if not args.skip_catboost:
        from catboost import __version__ as catboost_version

        versions["catboost"] = catboost_version
    analysis = {
        "analysis_run_id": metadata[b"analysis_run_id"].decode(),
        "feature_run_id": metadata[b"feature_run_id"].decode(), "model_run_id": "h1-multiscale-model-comparison-v1",
        "snapshot_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(),
        "versions": versions,
        "features": sets, "validation_start": VALIDATION_START, "test_start": TEST_START, "seed": SEED,
        "validation_brier": validation_scores, "choice_before_test": chosen, "baseline_probability": prior,
        "missing_by_feature": {name: int(np.isnan(values).sum()) for name, values in columns.items()},
        "chosen_parameters": {key: params for key, (_, _, _, params) in winners.items()},
        "catboost_feature_importance": {key: dict(zip(names, model.get_feature_importance().tolist(), strict=True))
                                        for key, (model, names, _, _) in winners.items() if key.startswith("catboost")},
        "split": {name: {"n": int(mask.sum()), "positive": int(target[mask].sum()),
                         "first_bin": int(times[mask].min()), "last_bin": int(times[mask].max())}
                  for name, mask in (("train", train), ("validation", validation), ("test", test))},
        "test": {key: metrics(target[test], probability) for key, probability in predicted.items()},
        "test_by_track_history": {},
    }
    for name, segment in (("no_prior_track_starts", columns["prior_track_starts_30d"][test] == 0),
                          ("has_prior_track_starts", columns["prior_track_starts_30d"][test] > 0)):
        if not segment.any():
            continue
        y = target[test][segment]
        analysis["test_by_track_history"][name] = {
            "n": int(segment.sum()), "positive_share": float(y.mean()),
            "brier": {key: brier_score_loss(y, p[segment]) for key, p in predicted.items()},
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(analysis, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    args.model.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"chosen": chosen, "baseline_probability": prior,
                 "models": {key: {"pipeline": model, "features": names} for key, (model, names, _, _) in winners.items()}}, args.model)
    if args.calibration:
        plot_calibration(analysis["test"], args.calibration)
    print(f"Fit on {train.sum():,}; validation {validation.sum():,}; test {test.sum():,}; selected on validation: {chosen}")


if __name__ == "__main__":
    main()
