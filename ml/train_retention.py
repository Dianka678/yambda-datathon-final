"""Evaluate whether recent self-selection improves next-day listening forecasts."""

import argparse
from collections import Counter, defaultdict
from itertools import groupby
import json
from operator import itemgetter
from pathlib import Path
import sys

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from model_diagnostics import feature_correlations
from train_h1 import metrics

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import label_for, single_labels
from listen_dislike_diagnostics import BUCKETS
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN

DAY = 86_400
TEST_DAY = (CUTOFF + DAY - 1) // DAY
VALIDATION_DAY = TEST_DAY - 28
BASELINE = ("starts_24h", "organic_24h", "starts_7d", "active_days_7d",
            "minutes_since_listen", "starts_1h", "starts_6h")
FRESH = ("organic_1h", "organic_6h", "distinct_known_organic_artists_6h",
         "max_organic_starts_same_known_artist_6h", "organic_unknown_artist_6h")


def observations(rows, artists):
    days = defaultdict(set)
    for _, item, ts, kind, source, ratio, duration in rows:
        if kind == "listen" and valid_id(item) and ts is not None and 0 <= ts <= LAST_BIN:
            days[ts // DAY].add((ts, item, source, ratio, duration))
    for previous, events in sorted(days.items()):
        day = previous + 1
        if day < 7 or (day + 1) * DAY > LAST_BIN:
            continue
        start = day * DAY
        recent = [event for event in events if event[0] >= start - 21_600]
        organic = [(ts, item) for ts, item, source, _, _ in recent if source == 1]
        recent_artists = Counter(label_for(artists, item) for _, item in organic)
        unknown = sum(recent_artists.pop(key, 0) for key in (-1, -2))
        history = [days.get(past, ()) for past in range(day - 7, day)]
        features = (
            len(events), sum(event[2] == 1 for event in events), sum(map(len, history)),
            sum(map(bool, history)), (start - max(event[0] for event in events)) / 60,
            sum(event[0] >= start - 3600 for event in recent), len(recent),
            sum(ts >= start - 3600 for ts, _ in organic), len(organic), len(recent_artists),
            max(recent_artists.values(), default=0), unknown,
        )
        yield day, int(day in days), features


def summarize(days, users, actual, predictions):
    result = {
        "n": len(actual), "users": int(len(np.unique(users))), "actual_pct": float(100 * actual.mean()),
        "models": {},
    }
    for key, predicted in predictions.items():
        result["models"][key] = {
            "brier": float(np.mean((predicted - actual) ** 2)),
            "log_loss": float(log_loss(actual, predicted)),
            "roc_auc": float(roc_auc_score(actual, predicted)),
            "average_precision": float(average_precision_score(actual, predicted)),
            "predicted_pct": float(100 * predicted.mean()),
        }
    result["weeks"] = []
    for week in np.unique(days // 7):
        mask = (days // 7) == week
        result["weeks"].append({
            "week": int(week + 1), "days": int(len(np.unique(days[mask]))), "n": int(mask.sum()),
            "actual_pct": float(actual[mask].mean() * 100),
            **{f"{key}_pct": float(values[mask].mean() * 100) for key, values in predictions.items()},
        })
    return result


def brier_delta_interval(actual, base, fresh, users):
    difference = (fresh - actual) ** 2 - (base - actual) ** 2
    _, inverse = np.unique(users, return_inverse=True)
    counts = np.bincount(inverse)
    totals = np.bincount(inverse, weights=difference)
    rng = np.random.default_rng(20261204)
    samples = []
    for _ in range(2000):
        indices = rng.integers(len(counts), size=len(counts))
        samples.append(totals[indices].sum() / counts[indices].sum())
    return {"estimate": float(difference.mean()), "ci95": np.quantile(samples, [0.025, 0.975]).tolist()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "output", "dashboard"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument("--ablation-output", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda flat/50m event file")
    artists, mapping = single_labels(args.artist, "artist_id")
    print("Building day-ahead observations", flush=True)
    index, features = [], []
    for uid, rows in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        for day, actual, values in observations(rows, artists):
            index.append((day, uid, actual))
            features.append(values)
    days, users, actual = np.asarray(index).T
    features = np.log1p(np.asarray(features, dtype=float))
    train = days < VALIDATION_DAY
    validation = (days >= VALIDATION_DAY) & (days < TEST_DAY)
    test = days >= TEST_DAY
    print(f"Fitting on {train.sum():,} rows, validating on {validation.sum():,}, testing on {test.sum():,}", flush=True)
    models = {key: make_pipeline(StandardScaler(), LogisticRegression(max_iter=500))
              for key in ("activity", "fresh")}
    columns = {"activity": len(BASELINE), "fresh": len(BASELINE) + len(FRESH)}
    for key, model in models.items():
        model.fit(features[train, :columns[key]], actual[train])
    prevalence = float(actual[train].mean())

    def evaluate(mask):
        predictions = {"constant": np.full(int(mask.sum()), prevalence)}
        for key, model in models.items():
            predictions[key] = model.predict_proba(features[mask, :columns[key]])[:, 1]
        results = summarize(days[mask], users[mask], actual[mask], predictions)
        results["brier_delta_fresh_minus_activity"] = brier_delta_interval(
            actual[mask], predictions["activity"], predictions["fresh"], users[mask])
        return results

    result = {"revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"],
              "buckets": list(BUCKETS), "day_seconds": DAY, "validation_first_day_index": VALIDATION_DAY,
              "test_first_day_index": TEST_DAY, "feature_groups": {"activity": BASELINE, "fresh": FRESH},
              "train_n": int(train.sum()), "train_positive_rate": prevalence,
              "validation": evaluate(validation), "test": evaluate(test)}
    payload = json.dumps(result, indent=2)
    args.output.write_text(payload + "\n", encoding="utf-8")
    args.dashboard.write_text(f"window.YAMBDA_RETENTION = {payload};\n", encoding="utf-8")
    if args.ablation_output:
        full = models["activity"].predict_proba(features[test, :len(BASELINE)])[:, 1]
        groups = (
            ("recency", ("minutes_since_listen",)),
            ("short_activity", ("starts_1h", "starts_6h")),
            ("day_activity", ("starts_24h", "organic_24h")),
            ("week_activity", ("starts_7d", "active_days_7d")),
        )
        ablation = {}
        reduced_week = None
        for key, names in groups:
            keep = [i for i, name in enumerate(BASELINE) if name not in names]
            model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500))
            model.fit(features[train][:, keep], actual[train])
            reduced = model.predict_proba(features[test][:, keep])[:, 1]
            ablation[key] = {"removed": names, **brier_delta_interval(actual[test], full, reduced, users[test])}
            if key == "week_activity":
                reduced_week = reduced
        diagnostics = summarize(days[test], users[test], actual[test], {
            "constant": np.full(int(test.sum()), prevalence), "without": reduced_week, "with": full,
        })
        diagnostics["models"] = {
            key: metrics(actual[test], prediction) for key, prediction in (
                ("constant", np.full(int(test.sum()), prevalence)), ("without", reduced_week), ("with", full))
        }
        diagnostics["correlations"] = feature_correlations({
            name: features[test, index] for index, name in enumerate(BASELINE)
            if name != "starts_1h"
        })
        args.ablation_output.write_text(json.dumps({
            "n_test": int(test.sum()), "event_sha256": FILE_SHA256, "test_first_day_index": TEST_DAY,
            "brier_full": float(np.mean((full - actual[test]) ** 2)), "brier_without_minus_full": ablation,
            "dashboard_diagnostics": diagnostics,
        }, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
