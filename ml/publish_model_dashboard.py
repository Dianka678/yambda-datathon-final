"""Publish checked model diagnostics and a feature matrix, without event rows."""

import argparse
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pyarrow.parquet as pq

from model_diagnostics import feature_correlations
from train_h1 import feature_sets

ROOT = Path(__file__).resolve().parents[1]
WEEK = 604_800


def depth_by_week(models_path, release, times, actual, features, mask):
    saved = joblib.load(models_path)["models"]
    predictions = {}
    for label, key in (("with", "catboost_history"), ("without", "catboost_no_gap_sensitivity")):
        model = saved[key]
        inputs = np.column_stack([features[name][mask] for name in model["features"]])
        predictions[label] = model["pipeline"].predict_proba(inputs)[:, 1]
        brier = np.mean((predictions[label] - actual) ** 2)
        if not np.isclose(brier, release["test"][key]["brier"], atol=1e-9, rtol=0):
            raise ValueError(f"Saved model {key} does not reproduce the reported error")
    weeks = times // WEEK
    rows = []
    for week in np.unique(weeks):
        select = weeks == week
        rows.append({
            "week": int(week + 1), "n": int(select.sum()),
            "partial": bool(week * WEEK < release["test_start"] or (week + 1) * WEEK > 26_000_005),
            "actual_pct": float(100 * actual[select].mean()),
            **{f"{label}_pct": float(100 * values[select].mean()) for label, values in predictions.items()},
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--output", default=ROOT / "dashboard/model-data.js", type=Path)
    args = parser.parse_args()
    reports = ROOT / "reports/experiments"
    h1 = json.loads((reports / "ml-h1.json").read_text(encoding="utf-8"))
    retention = json.loads((reports / "retention-features.json").read_text(encoding="utf-8"))
    if hashlib.sha256(args.snapshot.read_bytes()).hexdigest() != h1["snapshot_sha256"]:
        raise ValueError("Depth snapshot differs from the one used to generate metrics")
    table = pq.read_table(args.snapshot)
    times = table["prediction_time_bin"].to_numpy()
    test = times >= h1["test_start"]
    if int(test.sum()) != h1["split"]["test"]["n"]:
        raise ValueError("Depth late cohort does not match the published model")
    features, _ = feature_sets(table)
    columns = ("seconds_since_user_start", "prior_user_starts_1d", "prior_active_bins_7d",
               "prior_user_starts_30d", "prior_user_organic_30d", "prior_track_starts_30d")
    depth = {
        "n": int(test.sum()), "actual_pct": 100 * h1["split"]["test"]["positive"] / int(test.sum()),
        "models": {name: h1["test"][key] for name, key in (
            ("constant", "baseline"), ("without", "catboost_no_gap_sensitivity"),
            ("with", "catboost_history"), ("logistic", "logistic_history"), ("core", "catboost_base"),
        )},
        "correlations": feature_correlations({key: features[key][test] for key in columns}),
        "weeks": depth_by_week(args.models, h1, times[test], table["target"].to_numpy()[test], features, test),
    }
    result = {"depth": depth, "retention": retention["dashboard_diagnostics"]}
    payload = json.dumps(result, separators=(",", ":"), allow_nan=False)
    args.output.write_text(f"window.YAMBDA_MODEL_DIAGNOSTICS = {payload};\n", encoding="utf-8")


if __name__ == "__main__":
    main()
