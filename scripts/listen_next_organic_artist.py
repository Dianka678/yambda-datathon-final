"""Test shortlists for the next independently chosen artist after a recommendation start."""

import argparse
from collections import Counter, defaultdict
from itertools import groupby, islice
import json
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import label_for, single_labels
from listen_dislike_diagnostics import BUCKETS
from listen_next_start import DAY, WEEK
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN

LIMIT = 3


def forecast_rows(history, artists, early_popular, exclusions):
    recent = {}
    pending = []
    last_anchor_day = -1
    listens = (row for row in history if row[3] == "listen" and row[2] is not None and valid_id(row[1]))
    for timestamp, batch in groupby(listens, key=lambda row: row[2]):
        starts = {(row[1], row[4]) for row in batch}
        organic = {label_for(artists, item) for item, source in starts if source == 1}
        for index in range(len(pending) - 1, -1, -1):
            anchor, past, candidate = pending[index]
            if timestamp > anchor + DAY:
                pending.pop(index)
                exclusions["no_organic"] += 1
            elif organic:
                pending.pop(index)
                if len(organic) == 1 and min(organic) >= 0:
                    yield past, candidate, next(iter(organic))
                else:
                    exclusions["unknown_artist"] += 1
        if CUTOFF <= timestamp <= LAST_BIN - DAY and timestamp // DAY != last_anchor_day and len(starts) == 1:
            item, source = next(iter(starts))
            if source == 0:
                last_anchor_day = timestamp // DAY
                while recent and next(iter(recent.values())) < timestamp - WEEK:
                    del recent[next(iter(recent))]
                artist = label_for(artists, item)
                past = tuple(islice(reversed(recent), LIMIT))
                candidate = artist if artist in recent else None
                pending.append((timestamp, past, candidate))
        for artist in sorted(organic):
            if artist >= 0:
                if timestamp < CUTOFF:
                    early_popular[artist] += 1
                recent.pop(artist, None)
                recent[artist] = timestamp
    exclusions["no_organic"] += len(pending)


def score(rows, popular):
    users = defaultdict(Counter)
    changed = Counter()
    for uid, past, candidate, actual in rows:
        baseline = tuple(dict.fromkeys((*past, *popular)))[:LIMIT]
        boosted = (candidate, *baseline[:LIMIT - 1]) if candidate is not None and candidate not in baseline else baseline
        record = users[uid]
        for key, picks in (("popular", popular), ("history", baseline), ("history_and_current_artist", boosted)):
            record[key] += int(actual in picks)
        record["n"] += 1
        if boosted != baseline:
            changed.update(n=1, history=int(actual in baseline), history_and_current_artist=int(actual in boosted))
    totals = sum(users.values(), Counter())
    counts = np.array([row["n"] for row in users.values()])
    deltas = np.array([row["history_and_current_artist"] - row["history"] for row in users.values()])
    rng = np.random.default_rng(20261204)
    bootstrap = []
    for _ in range(2000):
        take = rng.integers(len(users), size=len(users))
        bootstrap.append(float(100 * deltas[take].sum() / counts[take].sum()))
    return {"known_outcomes": totals["n"], "users": len(users), "hits": {
        key: totals[key] for key in ("popular", "history", "history_and_current_artist")},
        "changed_lists": dict(changed),
        "adding_current_artist_delta_pp": float(100 * deltas.sum() / counts.sum()),
        "adding_current_artist_ci95_pp": np.quantile(bootstrap, [.025, .975]).tolist()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda event file")
    labels, mapping = single_labels(args.artist, "artist_id")
    popular, exclusions, test = Counter(), Counter(), []
    print("Tracing next self-selected artists", flush=True)
    for uid, rows in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda event: event[0]):
        test.extend((uid, *row) for row in forecast_rows(rows, labels, popular, exclusions))
    top = tuple(artist for artist, _ in sorted(popular.items(), key=lambda a: (-a[1], a[0]))[:LIMIT])
    result = {
        "revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"],
        "buckets": list(BUCKETS), "cutoff_seconds": CUTOFF, "horizon_seconds": DAY,
        "history_seconds": WEEK, "shortlist_size": LIMIT, "exclusions": dict(exclusions), **score(test, top),
    }
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Evaluated {len(test):,} next self-selected artist outcomes", flush=True)


if __name__ == "__main__":
    main()
