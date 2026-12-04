"""Describe the first next track start within 24 hours of an observed first listen."""

import argparse
from collections import Counter, defaultdict
from itertools import groupby
import json
from pathlib import Path

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import label_for, single_labels
from listen_dislike_diagnostics import BUCKETS, load_audio
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN
from yambda_audio_sample import GROUPS


DAY = 86_400
WEEK = 7 * DAY
SIMILARITY = 0.50
SOURCES = {0: "recommendation", 1: "organic"}


def classify(anchor_item, events, artists, audio, vectors):
    if len(events) != 1:
        return "ambiguous", "unknown", "unknown"
    item, source = next(iter(events))
    source_name = SOURCES.get(source, "ambiguous")
    if source_name == "ambiguous":
        return source_name, "unknown", "unknown"
    if item == anchor_item:
        return source_name, "same_track", "same_track"
    first_artist, next_artist = label_for(artists, anchor_item), label_for(artists, item)
    artist = "unknown" if min(first_artist, next_artist) < 0 else (
        "same_artist" if first_artist == next_artist else "different_artist")
    first_audio, next_audio = label_for(audio, anchor_item), label_for(audio, item)
    sound = "unknown" if min(first_audio, next_audio) < 0 else (
        "similar" if float(vectors[first_audio] @ vectors[next_audio]) >= SIMILARITY else "different")
    return source_name, artist, sound


def count_user(rows, artists, audio, vectors, results, weekly=None):
    seen = set()
    anchor = None
    added = 0
    previous_time = -1

    def record(first, outcome):
        first_time, _, first_source = first
        if first_time >= CUTOFF:
            results[first_source][outcome] += 1
        if weekly is not None:
            weekly[first_time // WEEK][first_source][outcome] += 1

    listens = (row for row in rows if row[3] == "listen" and row[2] is not None and valid_id(row[1]))
    for ts, batch in groupby(listens, key=lambda row: row[2]):
        if ts < previous_time:
            raise ValueError("Input must be sorted by time within each listener")
        previous_time = ts
        observed = False
        next_events = set()
        n_rows = 0
        for _, item, _, _, source, _, _ in batch:
            n_rows += 1
            next_events.add((item, source))
            observed = item in seen
            seen.add(item)
        if anchor is not None:
            first_time, first_item, first_source = anchor
            outcome = (classify(first_item, next_events, artists, audio, vectors) if ts - first_time <= DAY
                       else ("none", "unknown", "unknown"))
            record(anchor, outcome)
            anchor = None
        # Require a single recorded start in the user's anchor bin.
        first_allowed = CUTOFF if weekly is None else 0
        if n_rows == 1 and not observed and first_allowed <= ts <= LAST_BIN - DAY and source in SOURCES:
            anchor = ts, item, SOURCES[source]
            added += int(ts >= CUTOFF)
    if anchor is not None:
        record(anchor, ("none", "unknown", "unknown"))
    return added


def experiment(input_path, artist_path, audio_path):
    if file_digest(input_path) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda flat/50m event file")
    artists, mapping = single_labels(artist_path, "artist_id")
    audio, vectors = load_audio(audio_path)
    print(f"Loaded {len(vectors):,} audio vectors. Counting next starts.", flush=True)
    counts = {source: Counter() for source in SOURCES.values()}
    weekly = defaultdict(lambda: {source: Counter() for source in SOURCES.values()})
    users = anchors = 0
    for _, rows in groupby(selected_rows(input_path, early_only=False, buckets=BUCKETS), key=lambda row: row[0]):
        n = count_user(rows, artists, audio, vectors, counts, weekly)
        users += int(n > 0)
        anchors += n
    total = sum(count for rows in counts.values() for count in rows.values())
    if total != anchors:
        raise ValueError("Every anchor must have exactly one outcome")
    def distribution(groups):
        return {first: [{"next_source": source, "artist": artist, "sound": sound, "n": n}
                        for (source, artist, sound), n in sorted(rows.items())] for first, rows in groups.items()}

    return {"revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"],
            "audio_sha256": file_digest(audio_path), "audio_tracks": len(vectors), "audio_row_groups": GROUPS,
            "buckets": list(BUCKETS), "cutoff": CUTOFF, "horizon_seconds": DAY,
            "cosine_threshold": SIMILARITY, "users_with_anchors": users, "total_anchors": total,
            "distribution": distribution(counts), "week_anchor": 0, "week_seconds": WEEK,
            "weekly": {index: distribution(groups) for index, groups in sorted(weekly.items())}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("input", "artist", "audio", "output", "dashboard"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    results = experiment(args.input, args.artist, args.audio)
    serialized = json.dumps(results, indent=2)
    args.output.write_text(serialized + "\n", encoding="utf-8")
    dashboard = json.dumps(results, separators=(",", ":"))
    args.dashboard.write_text(f"window.YAMBDA_TRANSITIONS = {dashboard};\n", encoding="utf-8")
    print(f"Counted {results['total_anchors']:,} anchors from {results['users_with_anchors']:,} listeners")


if __name__ == "__main__":
    main()
