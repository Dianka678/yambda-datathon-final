"""Publish checked model diagnostics and a feature matrix, without event rows."""

import argparse
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

from model_diagnostics import feature_correlations
from train_h1 import feature_sets

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--output", default=ROOT / "dashboard/model-data.js", type=Path)
    args = parser.parse_args()
    reports = ROOT / "reports/experiments"
    h1 = json.loads((reports / "ml-h1.json").read_text(encoding="utf-8"))
    retention = json.loads((reports / "retention-features.json").read_text(encoding="utf-8"))
    if hashlib.sha256(args.snapshot.read_bytes()).hexdigest() != h1["snapshot_sha256"]:
        raise ValueError("Depth snapshot differs from the one used to generate metrics")
    table = pq.read_table(args.snapshot)
    test = table["prediction_time_bin"].to_numpy() >= h1["test_start"]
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
    }
    result = {"depth": depth, "retention": retention["dashboard_diagnostics"]}
    payload = json.dumps(result, separators=(",", ":"), allow_nan=False)
    args.output.write_text(f"window.YAMBDA_MODEL_DIAGNOSTICS = {payload};\n", encoding="utf-8")


if __name__ == "__main__":
    main()
