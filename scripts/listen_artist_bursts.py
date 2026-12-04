"""Compare interest in an artist after an isolated or familiar self-selected burst."""

import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from itertools import groupby
import json
from pathlib import Path
from statistics import median

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id, valid_number
from listen_catalog import label_for, single_labels
from listen_dislike_diagnostics import BUCKETS
from listen_next_start import DAY, WEEK
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN

GAP = 6 * 3600


def classify(events):
    deep = sorted({(ts, item) for ts, item, source, ratio, _ in events
                   if source == 1 and valid_number(ratio) and ratio > 50})
    times = [ts for ts, _ in deep]
    recent = {}
    for ts, at_time in groupby(deep, key=lambda row: row[0]):
        tracks = [item for _, item in at_time]
        if len(tracks) == 1 and CUTOFF <= ts <= LAST_BIN - WEEK:
            first = next((time for item, time in reversed(recent.items())
                          if item != tracks[0] and 0 < ts - time <= GAP), None)
            if first is not None and first >= 30 * DAY:
                start, end = bisect_left(times, first - 30 * DAY), bisect_left(times, first)
                history_days = len({t // DAY for t in times[start:end]})
                return ts, "isolated" if history_days == 0 else "regular" if history_days >= 3 else "occasional"
        for item in tracks:
            recent.pop(item, None)
            recent[item] = ts
        while recent and ts - next(iter(recent.values())) > GAP:
            del recent[next(iter(recent))]
    return None


def episodes(history, artists):
    timelines = defaultdict(set)
    for _, item, ts, kind, source, ratio, length in history:
        if kind != "listen" or ts is None or not valid_id(item) or source not in (0, 1):
            continue
        artist = label_for(artists, item)
        if artist >= 0:
            timelines[artist].add((ts, item, source, ratio, length))
    for events in timelines.values():
        anchor = classify(events)
        if anchor is None:
            continue
        start, cohort = anchor
        followup = defaultdict(list)
        for ts, _, source, ratio, length in events:
            if 0 < ts - start <= WEEK:
                relative_day = (ts - start - 1) // DAY
                followup[(source, relative_day)].append((ratio, length))
        yield cohort, followup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda event file")
    artists, mapping = single_labels(args.artist, "artist_id")
    counts = defaultdict(Counter)
    seconds = defaultdict(list)
    paired = defaultdict(lambda: defaultdict(list))
    print("Finding short self-selected bursts by artist", flush=True)
    for uid, history in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda row: row[0]):
        for cohort, events in episodes(history, artists):
            counts[cohort]["episodes"] += 1
            for source, label in ((0, "recommendation"), (1, "organic")):
                first, second = bool(events[source, 0]), bool(events[source, 1])
                any_day = [day for day in range(7) if events[source, day]]
                counts[cohort].update({f"{label}_day1": int(first), f"{label}_day2": int(second),
                                       f"{label}_week": int(bool(any_day)), f"{label}_repeat_days": int(len(any_day) >= 2)})
                paired[uid][(cohort, label)].append(int(first) - int(second))
                for day, window in ((0, "day1"), (1, "day2")):
                    for ratio, length in events[source, day]:
                        if valid_number(ratio) and ratio >= 0 and valid_number(length) and length > 0:
                            seconds[(cohort, label, window)].append(length * ratio / 100)
    result = {"revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"],
              "buckets": list(BUCKETS), "cutoff_seconds": CUTOFF, "burst_seconds": GAP, "groups": {}, "paired": {}}
    for cohort, values in counts.items():
        result["groups"][cohort] = dict(values)
        result["groups"][cohort]["depth_seconds"] = {
            f"{label}_{window}": {"n": len(s), "median": median(s) if s else None}
            for label in ("recommendation", "organic") for window in ("day1", "day2")
            for s in [seconds[(cohort, label, window)]]
        }
    rng = np.random.default_rng(20261204)
    for label in ("recommendation", "organic"):
        diffs = np.array([np.mean(groups["isolated", label]) - np.mean(groups["regular", label])
                          for groups in paired.values() if groups.get(("isolated", label)) and groups.get(("regular", label))])
        boot = [float(100 * rng.choice(diffs, len(diffs), replace=True).mean()) for _ in range(2000)] if len(diffs) else []
        result["paired"][label] = {"users": len(diffs), "extra_day1_to_day2_drop_pp": float(100 * diffs.mean()) if len(diffs) else None,
                                   "ci95_pp": np.quantile(boot, [.025, .975]).tolist() if boot else None}
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Counted {sum(row['episodes'] for row in counts.values()):,} bursts", flush=True)


if __name__ == "__main__":
    main()
