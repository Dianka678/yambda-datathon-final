"""Compare CatBoost with and without a listener's history of choosing the current artist."""

import argparse
from itertools import groupby
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id, valid_number
from listen_catalog import label_for, single_labels
from listen_dislike_diagnostics import BUCKETS
from listen_research import selected_rows

HOUR = 3600
DAY = 24 * HOUR
BASE = ("seconds_since_any_start", "seconds_since_any_self_selected_start",
        "starts_1h", "starts_6h", "starts_24h", "starts_7d", "self_selected_24h", "self_selected_7d", "artist_known")
ARTIST = ("seconds_since_self_selected_same_artist", "has_self_selected_same_artist_24h", "has_self_selected_same_artist_7d")
PARAMETERS = {"depth": 5, "iterations": 240, "learning_rate": .08, "thread_count": 4, "random_seed": 20261204}


def examples(rows, artists):
    seen = set()
    history, anchors = [], []
    last_organic = None
    organic_by_artist = {}
    listens = (row for row in rows if row[3] == "listen" and row[2] is not None and valid_id(row[1]))
    for timestamp, time_rows in groupby(listens, key=lambda row: row[2]):
        events = list(time_rows)
        uid, item, _, _, source, ratio, length = events[0]
        artist = label_for(artists, item)
        if (timestamp >= 7 * DAY and len(events) == 1 and item not in seen and source == 0
                and valid_number(ratio) and ratio >= 0):
            last_artist = organic_by_artist.get(artist)
            segment = int(length >= 120) + int(length >= 240) if valid_number(length) and length > 0 else -1
            anchors.append((
                uid, timestamp, int(ratio > 50), segment, int(artist >= 0),
                timestamp - history[-1][0] if history else np.nan,
                timestamp - last_organic if last_organic is not None else np.nan,
                timestamp - last_artist if last_artist is not None else np.nan,
            ))
        seen.update(row[1] for row in events)
        for track, flag in {(row[1], row[4]) for row in events}:
            history.append((timestamp, flag))
            if flag == 1:
                last_organic = timestamp
                label = label_for(artists, track)
                if label >= 0:
                    organic_by_artist[label] = timestamp
    if not anchors:
        return

    uid, time, target, segment, known, gap, organic_gap, artist_gap = np.asarray(anchors, dtype=float).T
    timestamps = np.asarray([time for time, _ in history])
    organic = np.r_[0, np.cumsum([source == 1 for _, source in history])]
    now, h1, h6, d1, d7 = [np.searchsorted(timestamps, time - horizon) for horizon in (0, HOUR, 6 * HOUR, DAY, 7 * DAY)]
    x = np.column_stack((
        gap, organic_gap, now - h1, now - h6, now - d1, now - d7,
        organic[now] - organic[d1], organic[now] - organic[d7], known, artist_gap,
        artist_gap <= DAY, artist_gap <= 7 * DAY,
    ))
    return np.column_stack((uid, time, target, segment, known)).astype(np.int64), x


def association(uid, target, length, known, artist_age):
    paired = np.isfinite(artist_age) & (artist_age <= DAY)
    short = known & paired
    other = known & ~paired
    groups = {}
    for key, select in (("chosen_24h", short), ("no_choice_24h", other)):
        groups[key] = {"n": int(select.sum()), "listen_plus": int(target[select].sum()),
                       "share": float(target[select].mean())}
    phi = float(np.corrcoef(paired[known].astype(int), target[known])[0, 1])
    sample = known & (length >= 0)
    _, strata = np.unique(uid[sample] * 3 + length[sample], return_inverse=True)
    recent = paired[sample]
    counts_a = np.bincount(strata, weights=recent)
    counts_b = np.bincount(strata, weights=~recent)
    comparable = (counts_a > 0) & (counts_b > 0)
    plus_a = np.bincount(strata, weights=recent * target[sample])
    plus_b = np.bincount(strata, weights=(~recent) * target[sample])
    diff = plus_a[comparable] / counts_a[comparable] - plus_b[comparable] / counts_b[comparable]
    comparable_uid = np.unique(uid[sample] * 3 + length[sample])[comparable] // 3
    _, listeners = np.unique(comparable_uid, return_inverse=True)
    deltas = np.bincount(listeners, weights=diff) / np.bincount(listeners)
    rng = np.random.default_rng(20261204)
    bootstrap = [float(rng.choice(deltas, len(deltas), replace=True).mean()) for _ in range(2000)]
    return {"groups": groups, "phi": phi, "paired_users": len(deltas), "paired_strata": int(comparable.sum()),
            "paired_difference_pp": float(100 * deltas.mean()),
            "paired_ci95_pp": (100 * np.quantile(bootstrap, [.025, .975])).tolist()}


def main():
    from catboost import CatBoostClassifier
    from train_h1 import TEST_START, VALIDATION_START, metrics
    from train_retention import brier_delta_interval

    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda event file")
    artists, mapping = single_labels(args.artist, "artist_id")
    print("Extracting past listening and artist choices", flush=True)
    chunks = []
    for _, rows in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda row: row[0]):
        result = examples(rows, artists)
        if result is not None:
            chunks.append(result)
    uid, time, target, length, known = np.concatenate([index for index, _ in chunks]).T
    x = np.concatenate([features for _, features in chunks])
    del chunks
    train = time < VALIDATION_START
    validation = (time >= VALIDATION_START) & (time < TEST_START)
    test = time >= TEST_START
    print(f"Fitting paired CatBoost models; test={test.sum():,}", flush=True)
    recent = x[test, len(BASE) + 1] == 1
    probabilities = {}
    validation_brier = {}
    for key, width in (("general_history", len(BASE)), ("plus_artist", x.shape[1])):
        model = CatBoostClassifier(**PARAMETERS, verbose=False, allow_writing_files=False)
        model.fit(x[train, :width], target[train], eval_set=(x[validation, :width], target[validation]), use_best_model=False)
        validation_prediction = model.predict_proba(x[validation, :width])[:, 1]
        validation_brier[key] = float(np.mean((validation_prediction - target[validation]) ** 2))
        probabilities[key] = model.predict_proba(x[test, :width])[:, 1]
    result = {
        "revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"], "buckets": list(BUCKETS),
        "validation_start": VALIDATION_START, "test_start": TEST_START, "params": PARAMETERS,
        "features": {"general_history": BASE, "plus_artist": BASE + ARTIST},
        "train_n": int(train.sum()), "validation_n": int(validation.sum()), "test_n": int(test.sum()),
        "test_users": int(len(np.unique(uid[test]))), "validation_brier": validation_brier,
        "test_metrics": {name: metrics(target[test], p) for name, p in probabilities.items()},
        "test_brier_delta_artist_minus_general": brier_delta_interval(
            target[test], probabilities["general_history"], probabilities["plus_artist"], uid[test]),
        "test_recent_artist": {
            "n": int(recent.sum()), "users": int(len(np.unique(uid[test][recent]))),
            "brier": {name: float(np.mean((p[recent] - target[test][recent]) ** 2)) for name, p in probabilities.items()},
        },
        "association": association(uid[test], target[test], length[test], known[test].astype(bool), x[test, len(BASE)]),
    }
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Saved {args.output}", flush=True)


if __name__ == "__main__":
    main()
