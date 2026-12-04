"""Measure same-album completion and continuation after an organic listen."""

import argparse
import json
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_artist_rerank import DAY, WARMUP
from listen_catalog import label_for, single_labels, usable
from listen_dislike_diagnostics import BUCKETS, length_band
from listen_research import CUTOFF, REPEATS, selected_rows
from listen_return import HORIZON, LAST_BIN
from listen_weekly_adaptation import bootstrap_mean

SEED = 20261210
PERIODS = ("early", "late")
DEPTHS = ("at_most_half", "above_half")


def catalog_pairs(artists, albums):
    size = min(len(artists), len(albums))
    labels_artist, labels_album = artists[:size], albums[:size]
    known = (labels_artist >= 0) & (labels_album >= 0)
    radix = int(labels_album.max()) + 1
    codes = labels_artist[known].astype(np.int64) * radix + labels_album[known]
    pairs, counts = np.unique(codes, return_counts=True)
    return pairs[counts >= 2], radix


def followup(plays, ts, item):
    start = bisect_right(plays, ts, key=itemgetter(0))
    delay, listen_plus = None, False
    for i in range(start, len(plays)):
        next_ts, next_item, plus = plays[i]
        if next_ts > ts + HORIZON:
            break
        if next_item == item:
            continue
        if delay is None:
            delay = next_ts - ts
        listen_plus |= plus
        if listen_plus:
            break
    return delay, listen_plus


def observe(rows, artists, albums, audit, measure_completion=True):
    def listens():
        for row in rows:
            audit["input_rows"] += 1
            if row[3] == "listen" and valid_id(row[1]) and valid_id(row[2]):
                yield row

    seen_items, latest, first_by_album = set(), {}, {}
    matched = defaultdict(lambda: np.zeros((2, 2), dtype=np.int64))
    rec_all, rec_artist, rec_album = [], defaultdict(list), defaultdict(list)
    for ts, chunk in groupby(listens(), key=itemgetter(2)):
        events, organic = defaultdict(set), defaultdict(list)
        for _, item, _, _, source, ratio, length in chunk:
            event = (source, ratio, length)
            audit["exact_duplicate_listen_copies"] += event in events[item]
            events[item].add(event)
        for item, records in events.items():
            first = item not in seen_items
            seen_items.add(item)
            artist, album = label_for(artists, item), label_for(albums, item)
            if len(records) != 1:
                if artist >= 0 and any(source == 1 for source, _, _ in records):
                    organic[artist].append((item, album, None))
                audit["conflicting_item_bins"] += 1
                continue
            source, ratio, length = next(iter(records))
            valid = usable((ts, "listen", source, ratio, length))
            if source == 1 and artist >= 0:
                organic[artist].append((item, album, bool(ratio > 50) if valid else None))
            if source != 0 or not valid:
                continue
            plus = ratio > 50
            if ts >= CUTOFF:
                rec_all.append((ts, item, plus))
                if artist >= 0:
                    rec_artist[artist].append((ts, item, plus))
                    if album >= 0:
                        rec_album[artist, album].append((ts, item, plus))
            if not measure_completion or not first or ts < WARMUP:
                continue
            audit["valid_first_recommendations_after_warmup"] += 1
            if artist < 0 or album < 0:
                audit["first_recommendations_without_unique_artist_and_album"] += 1
                continue
            anchor = latest.get(artist)
            if anchor is None:
                continue
            origin_ts, origin_item, origin_album, deep = anchor
            if origin_item == item or origin_album < 0 or deep is None or ts - origin_ts > HORIZON:
                continue
            key = (int(ts >= CUTOFF), int(deep), origin_ts, origin_item, length_band(length))
            matched[key][int(album == origin_album)] += (1, int(plus))

        # The whole current bin is held out of the history used for candidate selection.
        for artist, selections in organic.items():
            latest[artist] = (ts, *selections[0]) if len(selections) == 1 else None
            if not CUTOFF <= ts <= LAST_BIN - HORIZON:
                for item, album, deep in selections:
                    if album >= 0:
                        first_by_album.setdefault((artist, album), None)
                continue
            per_album = defaultdict(list)
            for item, album, deep in selections:
                if album >= 0:
                    per_album[album].append((item, deep))
            for album, items in per_album.items():
                anchor = (ts, *items[0]) if len(items) == 1 and items[0][1] is not None else None
                first_by_album.setdefault((artist, album), anchor)
    return matched, (first_by_album, rec_all, rec_artist, rec_album)


def compare_user(groups, totals, paired_totals):
    effects = defaultdict(list)
    for (period, depth, _, _, _), counts in groups.items():
        totals[period, depth] += counts
        n, l = counts.T
        if n.all():
            paired_totals[period, depth] += counts
            share = l / n
            effects[period, depth].append((100 * (share[1] - share[0]), int(n[1])))
    averages = {}
    for key, rows in effects.items():
        gaps, weights = zip(*rows, strict=True)
        averages[key] = float(np.average(gaps, weights=weights))
    return averages


def compare_signal_depth(groups, artists, matched_totals):
    contexts = defaultdict(lambda: np.zeros((2, 2), dtype=np.int64))
    for (period, depth, _, item, duration), counts in groups.items():
        artist = label_for(artists, item)
        for relation in (0, 1):
            if counts[relation, 0]:
                contexts[period, artist, duration, relation][depth] += counts[relation]
    effects = defaultdict(list)
    for (period, _, _, _), counts in contexts.items():
        n, l = counts.T
        if n.all():
            matched_totals[period] += counts
            shares = l / n
            effects[period].append((100 * (shares[1] - shares[0]), int(n[1])))
    averages = {}
    for period, rows in effects.items():
        gaps, weights = zip(*rows, strict=True)
        averages[period] = float(np.average(gaps, weights=weights))
    return averages


def record_followups(state, catalog, radix, results, delays):
    first_by_album, all_plays, per_artist, per_album = state
    for (artist, album), anchor in first_by_album.items():
        if anchor is None:
            continue
        code = artist * radix + album
        pos = bisect_left(catalog, code)
        if pos == len(catalog) or catalog[pos] != code:
            continue
        ts, item, deep = anchor
        if followup(all_plays, ts, item)[0] is None:
            continue
        group = int(deep)
        results[group]["eligible_signals"] += 1
        for label, plays in (("same_artist", per_artist.get(artist, ())),
                             ("same_album", per_album.get((artist, album), ()))):
            delay, plus = followup(plays, ts, item)
            if delay is not None:
                results[group][f"{label}_start_7d"] += 1
                results[group][f"{label}_start_24h"] += delay <= DAY
                results[group][f"{label}_listen_plus_7d"] += plus
                delays[group, label].append(delay)


def comparison_summary(raw, paired, effects, names, effect_name):
    def label(counts):
        return {name: {"n": int(n), "listen_plus": int(l), "share": float(l / n) if n else None}
                for name, (n, l) in zip(names, counts, strict=True)}
    samples = np.array(effects)
    return {"all_pairs": label(raw), "matched_pairs": label(paired), "matched_users": len(samples),
            effect_name: float(samples.mean()) if len(samples) else None,
            **(bootstrap_mean(samples[:, None], seed=SEED)[0] if len(samples) else {})}


def experiment(path, artist_file, album_file):
    artists, artist_profile = single_labels(artist_file, "artist_id")
    albums, album_profile = single_labels(album_file, "album_id")
    catalog, radix = catalog_pairs(artists, albums)
    audit, seen = Counter(), set()
    totals = np.zeros((2, 2, 2, 2), dtype=np.int64)
    paired_totals = np.zeros_like(totals)
    paired_depth_totals = np.zeros((2, 2, 2), dtype=np.int64)
    effects, depth_effects, delays = defaultdict(list), defaultdict(list), defaultdict(list)
    continuation = [Counter(), Counter()]
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("Expected contiguous rows by uid")
        seen.add(uid)
        groups, state = observe(rows, artists, albums, audit)
        for key, effect in compare_user(groups, totals, paired_totals).items():
            effects[key].append(effect)
        for period, effect in compare_signal_depth(groups, artists, paired_depth_totals).items():
            depth_effects[period].append(effect)
        record_followups(state, catalog, radix, continuation, delays)
    return {
        "revision": REVISION, "sha256": FILE_SHA256, "cohort_users": len(seen), "hash_buckets": list(BUCKETS),
        "cutoff": CUTOFF, "horizon_seconds": HORIZON, "seed": SEED, "bootstrap_repeats": REPEATS,
        "audit": dict(audit), "artist_mapping": artist_profile, "album_mapping": album_profile,
        "catalog_artist_album_pairs_with_other_track": len(catalog),
        "completion": {period: {depth: comparison_summary(
            totals[p, d], paired_totals[p, d], effects[p, d], ("other_album_same_artist", "same_album"),
            "equal_user_same_album_minus_other_pp")
                                for d, depth in enumerate(DEPTHS)} for p, period in enumerate(PERIODS)},
        "effect_of_initial_depth": {
            period: comparison_summary(totals[p].sum(axis=1), paired_depth_totals[p], depth_effects[p],
                                       DEPTHS, "equal_user_deep_minus_shallow_pp")
            for p, period in enumerate(PERIODS)
        },
        "continuation": {depth: {**continuation[i], "median_delay_seconds_observed": {
            label: float(np.median(delays[i, label])) if delays[i, label] else None
            for label in ("same_artist", "same_album")}}
            for i, depth in enumerate(DEPTHS)},
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, (comparison, timing) = plt.subplots(1, 2, figsize=(11, 4.3), layout="constrained")
    for i, (period, color) in enumerate(zip(PERIODS, ("#697d9b", "#355bc0"), strict=True)):
        cell = result["completion"][period]["above_half"]
        comparison.hlines(i, *cell["ci95_pp"], color=color, linewidth=2)
        comparison.scatter(cell["equal_user_same_album_minus_other_pp"], i, color=color)
    comparison.axvline(0, color="#505a68", linestyle="--", linewidth=1)
    comparison.set(yticks=[0, 1], yticklabels=["Раннее окно", "Позднее окно"],
                   ylim=(-.5, 1.5), xlabel="Listen+ · тот же альбом минус другой, п. п.",
                   title="После самостоятельного прослушивания >50%")
    comparison.invert_yaxis()
    for i, (depth, name, color) in enumerate((
        ("at_most_half", "Исходное ≤50%", "#697d9b"), ("above_half", "Исходное >50%", "#355bc0"),
    )):
        cell = result["continuation"][depth]
        rates = [100 * cell[f"{group}_listen_plus_7d"] / cell["eligible_signals"]
                 for group in ("same_artist", "same_album")]
        bars = timing.bar(np.arange(2) + (i - .5) * .35, rates, width=.32, color=color, label=name)
        timing.bar_label(bars, fmt="%.1f%%", padding=3)
    timing.set(xticks=[0, 1], xticklabels=["Тот же артист", "Тот же альбом"],
               ylabel="% исходных сигналов", title="Другой трек с Listen+ за 7 суток")
    timing.legend(frameon=False)
    comparison.grid(axis="x", alpha=.2)
    timing.grid(axis="y", alpha=.2)
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "artist", "album", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.artist, args.album)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
