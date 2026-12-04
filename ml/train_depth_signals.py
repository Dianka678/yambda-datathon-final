"""Test whether recent organic choice and source shifts predict Listen+."""

import argparse
from itertools import groupby
import json
from pathlib import Path
import sys

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from train_h1 import metrics, VALIDATION_START, TEST_START
from train_retention import brier_delta_interval

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id, valid_number
from listen_catalog import label_for, single_labels
from listen_dislike_diagnostics import BUCKETS
from listen_research import selected_rows

HOUR = 3600
BASE = ("starts_1h", "starts_6h", "starts_24h", "starts_7d", "organic_7d", "minutes_since_start")
CHOICE = ("organic_1h", "organic_6h", "same_artist_chosen_last_1h", "same_artist_chosen_last_6h", "artist_known")
SHIFT = ("organic_share_change_6h", "recommended_count_change_6h",
         "organic_share_up_and_recommended_count_down", "both_windows_have_starts")


def examples(rows, artists):
    starts = []
    anchors = []
    seen, last_organic = set(), {}
    for ts, events in groupby(
        (row for row in rows if row[3] == "listen" and row[2] is not None and valid_id(row[1])),
        key=lambda row: row[2],
    ):
        events = list(events)
        uid, item, _, _, source, ratio, _ = events[0]
        if len(events) == 1 and item not in seen and source == 0 and ts >= 7 * 24 * HOUR and valid_number(ratio) and ratio >= 0:
            artist = label_for(artists, item)
            previous = last_organic.get(artist)
            age = ts - previous if previous is not None else float("inf")
            minutes = (ts - starts[-1][0]) / 60 if starts else 7 * 24 * 60
            anchors.append((uid, ts, int(ratio > 50), minutes, age, int(artist >= 0)))
        for _, track, _, _, flag, _, _ in events:
            seen.add(track)
            artist = label_for(artists, track)
            if flag == 1 and artist >= 0:
                last_organic[artist] = ts
        starts.extend((ts, flag) for track, flag in {(row[1], row[4]) for row in events})
    if not anchors:
        return
    uid, time, target, minutes, age, known = np.asarray(anchors).T
    events = np.asarray([ts for ts, _ in starts])
    organic = np.r_[0, np.cumsum([flag == 1 for _, flag in starts])]
    recommended = np.r_[0, np.cumsum([flag == 0 for _, flag in starts])]
    now, h1, h6, h12, d1, d7 = [np.searchsorted(events, time - hours * HOUR) for hours in (0, 1, 6, 12, 24, 168)]
    known_recent = organic[now] - organic[h6] + recommended[now] - recommended[h6]
    known_previous = organic[h6] - organic[h12] + recommended[h6] - recommended[h12]
    coverage = (known_recent > 0) & (known_previous > 0)
    share = (organic[now] - organic[h6]) / np.maximum(known_recent, 1)
    earlier_share = (organic[h6] - organic[h12]) / np.maximum(known_previous, 1)
    rec_change = (recommended[now] - recommended[h6]) - (recommended[h6] - recommended[h12])
    shift = np.where(coverage, share - earlier_share, 0)
    features = np.column_stack((
        np.log1p(np.column_stack((now-h1, now-h6, now-d1, now-d7, organic[now]-organic[d7], minutes))),
        np.log1p(organic[now]-organic[h1]), np.log1p(organic[now]-organic[h6]),
        age <= HOUR, age <= 6*HOUR, known,
        shift, np.sign(rec_change) * np.log1p(abs(rec_change)), coverage & (shift > 0) & (rec_change < 0), coverage,
    ))
    yield np.column_stack((uid, time, target)).astype(np.int64), features


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda event file")
    artists, mapping = single_labels(args.artist, "artist_id")
    print("Extracting depth signals", flush=True)
    chunks = []
    for _, rows in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda row: row[0]):
        chunks.extend(examples(rows, artists))
    uid, times, target = np.concatenate([index for index, _ in chunks]).T
    x = np.concatenate([features for _, features in chunks])
    train = times < VALIDATION_START
    validation = (times >= VALIDATION_START) & (times < TEST_START)
    test = times >= TEST_START
    print(f"Comparing models on {int(test.sum()):,} late starts", flush=True)
    predictions = {"constant": np.full(int(test.sum()), target[train].mean())}
    validation_brier = {}
    for key, width in (("activity", len(BASE)), ("organic", len(BASE + CHOICE)), ("organic_shift", x.shape[1])):
        model = make_pipeline(StandardScaler(), LogisticRegression(solver="liblinear"))
        model.fit(x[train, :width], target[train])
        probability = model.predict_proba(x[validation, :width])[:, 1]
        validation_brier[key] = float(np.mean((probability - target[validation]) ** 2))
        predictions[key] = model.predict_proba(x[test, :width])[:, 1]
    eligible = x[test, -2] > 0
    result = {
        "revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"], "buckets": list(BUCKETS),
        "validation_start": VALIDATION_START, "test_start": TEST_START, "features": [BASE, CHOICE, SHIFT],
        "n_train": int(train.sum()), "n_validation": int(validation.sum()), "n_test": int(test.sum()),
        "test_users": int(len(np.unique(uid[test]))), "actual_share": float(target[test].mean()),
        "test_shift_count": int(eligible.sum()), "test_shift_actual_share": float(target[test][eligible].mean()),
        "validation_brier": validation_brier,
        "test_metrics": {key: metrics(target[test], values) for key, values in predictions.items()},
        "test_brier_deltas": {
            key: brier_delta_interval(target[test], predictions[base], predictions[variant], uid[test])
            for key, base, variant in (("organic_minus_activity", "activity", "organic"),
                                       ("shift_minus_organic", "organic", "organic_shift"),
                                       ("shift_minus_activity", "activity", "organic_shift"))
        },
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
