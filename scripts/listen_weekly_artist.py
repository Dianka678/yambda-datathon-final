"""Count same-artist continuations after weekly deep organic starts."""

import argparse
from collections import Counter, defaultdict
from itertools import groupby
import json
from pathlib import Path

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_artist_interest import DAY
from listen_catalog import label_for, single_labels, usable
from listen_dislike_diagnostics import BUCKETS
from listen_research import selected_rows
from listen_return import LAST_BIN

WEEK = 7 * DAY


def episodes(rows, artists):
    timelines = defaultdict(lambda: defaultdict(dict))
    for _, item, ts, kind, source, ratio, duration in rows:
        if kind != "listen" or ts is None or not 0 <= ts <= LAST_BIN or source not in (0, 1) or not valid_id(item):
            continue
        artist = label_for(artists, item)
        if artist >= 0:
            starts = timelines[artist][ts]
            key = (source, item)
            deep_organic = source == 1 and usable((ts, kind, source, ratio, duration)) and ratio > 50
            starts[key] = starts.get(key, False) or deep_organic
    for timeline in timelines.values():
        closest = ({}, {})
        weekly = {}
        for ts in sorted(timeline, reverse=True):
            starts = timeline[ts]
            deep_items = [item for (_, item), deep in starts.items() if deep]
            if len(deep_items) == 1 and ts <= LAST_BIN - DAY:
                anchor = deep_items[0]
                weekly[ts // WEEK] = tuple(any(item != anchor and time <= ts + DAY for item, time in upcoming.items())
                                           for upcoming in closest)
            # At most two distinct tracks per source are needed to exclude the anchor track.
            for source, item in starts:
                upcoming = closest[source]
                upcoming.pop(item, None)
                upcoming[item] = ts
                if len(upcoming) > 2:
                    del upcoming[next(iter(upcoming))]
        yield from weekly.items()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "dashboard"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda flat/50m event file")
    artists, mapping = single_labels(args.artist, "artist_id")
    counts = defaultdict(Counter)
    for _, history in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda event: event[0]):
        for week, (recommended, organic) in episodes(history, artists):
            counts[week].update(episodes=1, any=int(recommended or organic),
                                recommendation=int(recommended), organic=int(organic))
    result = {"revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"],
              "buckets": list(BUCKETS), "week_anchor": 0, "week_seconds": WEEK, "horizon_seconds": DAY,
              "last_observed_second": LAST_BIN,
              "rows": [{"week_index": index, "partial": (index + 1) * WEEK - 5 > LAST_BIN - DAY, **stats}
                       for index, stats in sorted(counts.items())]}
    args.dashboard.write_text("window.YAMBDA_WEEKLY_ARTIST = " + json.dumps(result, indent=2) + ";\n", encoding="utf-8")
    print(f"Counted {sum(row['episodes'] for row in result['rows']):,} user–artist weeks")


if __name__ == "__main__":
    main()
