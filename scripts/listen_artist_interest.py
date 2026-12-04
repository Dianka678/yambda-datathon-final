"""Follow deep self-selected artist starts into subsequent recommendation starts."""

import argparse
from collections import defaultdict, deque
from dataclasses import dataclass, field
from itertools import groupby
import json
from pathlib import Path
from statistics import median

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import label_for, single_labels, usable
from listen_dislike_diagnostics import BUCKETS
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN


DAY = 86_400
WINDOWS = (DAY, 3 * DAY, 7 * DAY)
COHORTS = ("new", "occasional", "regular")


@dataclass
class Episode:
    start: int
    item: int
    cohort: str
    # Earliest recommendation bin in each interval. None means tied outcomes in the bin.
    starts: dict = field(default_factory=dict)


def trace(rows, artists):
    history = defaultdict(deque)
    episodes = {}
    valid = ((item, ts, source, ratio, duration) for _, item, ts, kind, source, ratio, duration in rows
             if kind == "listen" and ts is not None and valid_id(item))
    for ts, time_rows in groupby(valid, key=lambda event: event[1]):
        organic, recommendations = defaultdict(set), defaultdict(set)
        for item, _, source, ratio, duration in time_rows:
            artist = label_for(artists, item)
            if artist < 0:
                continue
            if source == 1 and usable((ts, "listen", source, ratio, duration)) and ratio > 50:
                organic[artist].add(item)
            elif source == 0 and artist in episodes:
                recommendations[artist].add((item, ratio, duration))
        for artist, events in recommendations.items():
            episode = episodes[artist]
            gap = ts - episode.start
            if not 0 < gap <= WINDOWS[-1]:
                continue
            interval = next(i for i, limit in enumerate(WINDOWS) if gap <= limit)
            if interval in episode.starts:
                continue
            other = {(item, r, d) for item, r, d in events if item != episode.item}
            if not other:
                continue
            if len(other) == 1:
                _, ratio, duration = next(iter(other))
                episode.starts[interval] = ((ratio > 50, duration * ratio / 100)
                                            if usable((ts, "listen", 0, ratio, duration)) else None)
            else:
                episode.starts[interval] = None
        for artist, items in organic.items():
            days = history[artist]
            if artist not in episodes and len(items) == 1 and CUTOFF <= ts <= LAST_BIN - WINDOWS[-1]:
                while days and days[0] < ts - 30 * DAY:
                    days.popleft()
                cohort = COHORTS[int(bool(days)) + int(len(days) >= 3)]
                episodes[artist] = Episode(ts, next(iter(items)), cohort)
            if days and days[-1] // DAY == ts // DAY:
                days[-1] = ts
            else:
                days.append(ts)
    return episodes


class Group:
    def __init__(self):
        self.episodes = 0
        self.reach = [0, 0, 0]
        self.starts = [0, 0, 0]
        self.plus = [0, 0, 0]
        self.seconds = [[], [], []]

    def add(self, episode):
        self.episodes += 1
        if episode.starts:
            for bucket in range(min(episode.starts), 3):
                self.reach[bucket] += 1
        for bucket, outcome in episode.starts.items():
            self.starts[bucket] += 1
            if outcome is not None:
                plus, seconds = outcome
                self.plus[bucket] += int(plus)
                self.seconds[bucket].append(seconds)

    def export(self):
        return {"episodes": self.episodes, "reach": self.reach, "starts": self.starts, "plus": self.plus,
                "depth_n": [len(values) for values in self.seconds],
                "median_seconds": [round(median(values), 2) if values else None for values in self.seconds]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("input", "artist", "output", "dashboard"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda flat/50m event file")
    artists, mapping = single_labels(args.artist, "artist_id")
    print("Counting artist episodes and deep recommendation starts", flush=True)
    groups, by_artist = defaultdict(Group), defaultdict(Group)
    users = 0
    for _, rows in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda row: row[0]):
        episodes = trace(rows, artists)
        users += int(bool(episodes))
        for artist, episode in episodes.items():
            groups[episode.cohort].add(episode)
            by_artist[artist, episode.cohort].add(episode)
    artist_sizes = defaultdict(int)
    for (artist, _), stats in by_artist.items():
        artist_sizes[artist] += stats.episodes
    top_artists = sorted(artist_sizes, key=lambda artist: (-artist_sizes[artist], artist))[:8]
    exported = {"revision": REVISION, "event_sha256": FILE_SHA256, "artist_sha256": mapping["sha256"],
                "buckets": list(BUCKETS), "cutoff": CUTOFF, "windows": WINDOWS, "users": users,
                "all": {key: groups[key].export() for key in COHORTS},
                "artists": [{"artist_id": artist, "groups": {key: by_artist[artist, key].export() for key in COHORTS}}
                            for artist in top_artists]}
    serialized = json.dumps(exported, indent=2)
    args.output.write_text(serialized + "\n", encoding="utf-8")
    args.dashboard.write_text(f"window.YAMBDA_ARTIST_INTEREST = {serialized};\n", encoding="utf-8")
    print(f"Counted {sum(group.episodes for group in groups.values()):,} artist episodes from {users:,} listeners")


if __name__ == "__main__":
    main()
