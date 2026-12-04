"""Measure follow-up starts after the listener chooses a different artist."""

import argparse
from collections import Counter, defaultdict
from itertools import groupby
import json
from pathlib import Path
from statistics import median

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import label_for, single_labels
from listen_dislike_diagnostics import BUCKETS
from listen_next_start import DAY
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN

WINDOWS = (3600, 21_600, DAY)


def switches(history, artists):
    listens = (row for row in history if row[3] == "listen" and row[2] is not None and valid_id(row[1]))
    bins = [(ts, {(row[1], row[4]) for row in rows}) for ts, rows in groupby(listens, key=lambda row: row[2])]
    anchors = {}
    anchor_day = -1
    previous_artist = -1
    previous_ts = -DAY
    for index, (ts, events) in enumerate(bins):
        item, source = next(iter(events)) if len(events) == 1 else (None, None)
        artist = label_for(artists, item) if item is not None else -1
        if (CUTOFF <= ts <= LAST_BIN - DAY and source == 1 and 0 <= previous_artist != artist
                and artist >= 0 and ts - previous_ts <= DAY and anchor_day != ts // DAY):
            anchors[index] = (artist, item)
            anchor_day = ts // DAY
        previous_artist, previous_ts = artist, ts
    if not anchors:
        return

    closest = defaultdict(dict)
    following = None
    for index in range(len(bins) - 1, -1, -1):
        ts, events = bins[index]
        if index in anchors:
            artist, item = anchors[index]
            route, relation = "none", "unknown"
            if following is not None and following[0] - ts <= DAY:
                next_events = following[1]
                next_item, source = next(iter(next_events)) if len(next_events) == 1 else (None, None)
                route = {0: "recommendation", 1: "organic"}.get(source, "ambiguous")
                if route != "ambiguous":
                    next_artist = label_for(artists, next_item)
                    relation = ("same_track" if next_item == item else "same_artist" if next_artist == artist else
                                "different_artist" if next_artist >= 0 else "unknown")
            delays = []
            for source in (0, 1):
                delay = next((value - ts for track, value in reversed(closest[artist, source].items())
                              if track != item and value - ts <= DAY), None)
                delays.append(delay)
            yield route, relation, *delays
        for item, source in events:
            artist = label_for(artists, item)
            if artist >= 0 and source in (0, 1):
                upcoming = closest[artist, source]
                upcoming.pop(item, None)
                upcoming[item] = ts
                if len(upcoming) > 2:
                    del upcoming[next(iter(upcoming))]
        following = ts, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda event file")
    labels, mapping = single_labels(args.artist, "artist_id")
    totals = Counter()
    routes = defaultdict(Counter)
    both = []
    users = 0
    print("Tracing new artists after self-selected switches", flush=True)
    for _, rows in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda event: event[0]):
        listener_had_switch = False
        for route, relation, rec, organic in switches(rows, labels):
            listener_had_switch = True
            routes[route][relation] += 1
            for hours in WINDOWS:
                totals[f"rec_{hours}s"] += int(rec is not None and rec <= hours)
                totals[f"organic_{hours}s"] += int(organic is not None and organic <= hours)
            if rec is not None and organic is not None:
                both.append(rec - organic)
        users += int(listener_had_switch)
    result = {
        "revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"],
        "buckets": list(BUCKETS), "cutoff_seconds": CUTOFF, "horizon_seconds": DAY,
        "switches": sum(counts.total() for counts in routes.values()), "users": users,
        "first_next": {key: dict(value) for key, value in routes.items()},
        "cumulative_other_track_same_artist": dict(totals),
        "both_sources": {
            "n": len(both), "recommendation_later": sum(value > 0 for value in both),
            "recommendation_earlier": sum(value < 0 for value in both), "tied_bin": both.count(0),
            "median_recommendation_minus_organic_seconds": median(both) if both else None,
        },
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Counted {result['switches']:,} artist switches", flush=True)


if __name__ == "__main__":
    main()
