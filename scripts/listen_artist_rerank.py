"""Replay past recommendation starts with and without a recent artist signal."""

import argparse
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import blake2s
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import label_for, single_labels, usable
from listen_dislike_diagnostics import BUCKETS, length_band
from listen_feedback import after
from listen_research import CUTOFF, REPEATS, selected_rows
from listen_return import HORIZON, LAST_BIN
from listen_weekly_adaptation import bootstrap_mean

DAY = 86_400
WARMUP = 30 * DAY
MIN_CANDIDATES = 5
TOP = 3
SMOOTH = 100
SEED = 20261208
POLICIES = ("length", "ever", "recency", "recent_boost")


@dataclass(slots=True)
class Candidate:
    item: int
    artist: int
    length_group: int
    history_group: int
    listen_plus: int
    disliked: int
    fresh_24h: bool = False


def phase(day_start):
    end = day_start + DAY
    if WARMUP <= day_start and end <= CUTOFF - DAY:
        return "train"
    if day_start >= CUTOFF and end <= LAST_BIN - HORIZON + 1:
        return "test"
    return None


def familiarity(organic, artist, day_start):
    last = organic.get(artist)
    return 0 if last is None else (2 if day_start - last <= HORIZON else 1)


def first_other_after(plays, ts, item):
    index = bisect_right(plays, ts, key=itemgetter(0))
    for i in range(index, len(plays)):
        next_ts, next_item = plays[i]
        if next_ts > ts + HORIZON:
            break
        if next_item != item:
            return next_ts
    return None


def user_candidates(rows, artists, train, audit, artist_sizes):
    timeline, dislikes = [], defaultdict(list)
    for _, item, ts, kind, source, ratio, length in rows:
        audit["input_rows"] += 1
        if valid_id(item) and valid_id(ts):
            if kind == "listen":
                timeline.append((ts, item, source, ratio, length))
            elif kind == "dislike" and ts >= CUTOFF:
                dislikes[item].append(ts)

    seen_items, organic, first_organic = set(), {}, {}
    rec_starts, by_artist, test_days = [], defaultdict(list), []
    for day, day_rows in groupby(timeline, key=lambda row: row[0] // DAY):
        day_start = day * DAY
        segment = phase(day_start)
        test_group, organic_updates = [], {}
        for ts, bin_rows in groupby(day_rows, key=itemgetter(0)):
            events = defaultdict(set)
            for _, item, source, ratio, length in bin_rows:
                record = (source, ratio, length)
                audit["extra_exact_listens"] += record in events[item]
                events[item].add(record)
            for item, records in events.items():
                first = item not in seen_items
                seen_items.add(item)
                if len(records) != 1:
                    if segment and first:
                        audit["excluded_first_bin_conflict"] += 1
                    continue
                source, ratio, length = next(iter(records))
                if not usable((ts, "listen", source, ratio, length)):
                    continue
                artist = label_for(artists, item)
                if source == 1 and artist >= 0:
                    organic_updates[artist] = ts
                    previous = first_organic.setdefault(artist, (ts, item))
                    if previous[0] == ts and previous[1] != item:
                        first_organic[artist] = (ts, None)
                    continue
                if source != 0:
                    continue
                if ts >= CUTOFF:
                    rec_starts.append((ts, item))
                    if artist >= 0:
                        by_artist[artist].append((ts, item))
                if not first or not segment:
                    continue
                if artist < 0:
                    audit["excluded_recommendation_without_unique_artist"] += 1
                    continue
                length_group = length_band(length)
                history_group = familiarity(organic, artist, day_start)
                positive = int(ratio > 50)
                if segment == "train":
                    train[length_group, history_group] += (1, positive)
                else:
                    disliked = int(after(dislikes[item], ts) > 0) if item in dislikes else 0
                    last_organic = organic.get(artist)
                    fresh_24h = last_organic is not None and day_start - last_organic <= DAY
                    test_group.append(Candidate(item, artist, length_group, history_group, positive, disliked, fresh_24h))
        organic.update(organic_updates)
        if test_group:
            audit["test_candidate_tracks"] += len(test_group)
            audit["test_days_with_candidates"] += 1
            if len(test_group) >= MIN_CANDIDATES:
                test_days.append(test_group)

    delays, catalog_delays = [], []
    for artist, (ts, item) in first_organic.items():
        if item is None or not CUTOFF <= ts <= LAST_BIN - HORIZON:
            continue
        audit["fresh_artist_signals_full_followup"] += 1
        if first_other_after(rec_starts, ts, item) is None:
            continue
        audit["signals_with_other_recommended_start"] += 1
        other_catalog_track = artist_sizes[artist] >= 2
        if other_catalog_track:
            audit["signals_with_catalog_alternative_and_other_recommended_start"] += 1
        found = first_other_after(by_artist[artist], ts, item) if artist in by_artist else None
        if found is not None:
            delays.append(found - ts)
            if other_catalog_track:
                catalog_delays.append(found - ts)
    return test_days, delays, catalog_delays


def fit_scores(train):
    n, l = train.sum(axis=1).T
    baseline = (l + 1) / (n + 2)
    history_n = np.column_stack((train[:, 0, 0], train[:, 1:, 0].sum(axis=1)))
    history_l = np.column_stack((train[:, 0, 1], train[:, 1:, 1].sum(axis=1)))
    ever = (history_l + SMOOTH * baseline[:, None]) / (history_n + SMOOTH)
    fresh = (train[:, :, 1] + SMOOTH * baseline[:, None]) / (train[:, :, 0] + SMOOTH)
    return baseline, ever, fresh


def break_tie(uid, item):
    return blake2s(f"{uid}:{item}".encode("ascii"), digest_size=8).digest()


def rank_day(uid, candidates, scores):
    baseline, ever, fresh = scores
    entries = []
    for c in candidates:
        tie = break_tie(uid, c.item)
        known = ever[c.length_group, int(c.history_group > 0)]
        recency = fresh[c.length_group, c.history_group]
        entries.append((c, tie, (baseline[c.length_group], known, recency, (int(c.history_group == 2), known))))
    return [[c for c, _, _ in sorted(entries, key=lambda row: (row[2][i], row[1]), reverse=True)[:TOP]]
            for i in range(len(POLICIES))]


def count_swaps(changes, before, after_rank):
    old, new = ({candidate.item: candidate for candidate in group} for group in (before, after_rank))
    if old.keys() == new.keys():
        return
    added = [new[item] for item in new.keys() - old.keys()]
    removed = [old[item] for item in old.keys() - new.keys()]
    added_positive = sum(c.listen_plus for c in added)
    removed_positive = sum(c.listen_plus for c in removed)
    changes["days_with_changed_top3"] += 1
    changes["promoted_tracks"] += len(added)
    changes["promoted_listen_plus"] += added_positive
    changes["promoted_recent_artist"] += sum(c.history_group == 2 for c in added)
    changes["demoted_listen_plus"] += removed_positive
    changes["days_improved"] += added_positive > removed_positive
    changes["days_declined"] += added_positive < removed_positive


def evaluate(users, scores):
    totals = np.zeros((len(POLICIES), 4), dtype=np.int64)
    per_user = []
    changes, boost_changes = Counter(), Counter()
    days = 0
    for uid, groups in users:
        count = np.zeros_like(totals)
        for candidates in groups:
            rankings = rank_day(uid, candidates, scores)
            days += 1
            for i, ranked in enumerate(rankings):
                count[i] += (
                    sum(c.listen_plus for c in ranked),
                    sum(c.disliked for c in ranked),
                    sum(c.history_group == 2 for c in ranked),
                    len({c.artist for c in ranked}),
                )
            count_swaps(changes, rankings[1], rankings[2])
            count_swaps(boost_changes, rankings[0], rankings[3])
        totals += count
        per_user.append(100 * count[:, 0] / (TOP * len(groups)))
    user_rates = np.stack(per_user)
    effects = user_rates - user_rates[:, 1:2]
    boost_vs_length = user_rates[:, 3] - user_rates[:, 0]
    intervals = bootstrap_mean(np.column_stack((effects, boost_vs_length)), seed=SEED)
    slots = TOP * days
    return {
        "eligible_users": len(users), "eligible_days": days, "top_k": TOP, "slots_per_policy": slots,
        "policies": {
            name: {
                "listen_plus": int(l), "listen_plus_share": float(l / slots),
                "equal_user_listen_plus_pct": float(user_rates[:, i].mean()),
                "seven_day_dislikes": int(d), "seven_day_dislikes_per_1000": float(1000 * d / slots),
                "recent_artist_share": float(r / slots), "different_artists_per_day": float(a / days),
                "equal_user_delta_vs_ever_pp": float(effects[:, i].mean()), **intervals[i],
            }
            for i, (name, (l, d, r, a)) in enumerate(zip(POLICIES, totals, strict=True))
        },
        "recency_vs_ever_changes": dict(changes),
        "recent_boost_vs_length": {"equal_user_delta_pp": float(boost_vs_length.mean()), **intervals[-1],
                                  "changes": dict(boost_changes)},
    }


def signal_summary(denominator, delays):
    return {
        "with_other_recommended_start": denominator,
        "with_same_artist_start_7d": len(delays),
        "with_same_artist_start_24h": sum(delay <= DAY for delay in delays),
        "median_delay_seconds_if_same_artist_started": float(np.median(delays)) if delays else None,
    }


def experiment(path, artist_file):
    artists, artist_profile = single_labels(artist_file, "artist_id")
    artist_sizes = np.bincount(artists[artists >= 0])
    train = np.zeros((3, 3, 2), dtype=np.int64)
    seen, audit, users, delays, catalog_delays = set(), Counter(), [], [], []
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("The pinned input must have contiguous rows by uid")
        seen.add(uid)
        test_days, first_followup, catalog_followup = user_candidates(rows, artists, train, audit, artist_sizes)
        delays.extend(first_followup)
        catalog_delays.extend(catalog_followup)
        if test_days:
            users.append((uid, test_days))
    scores = fit_scores(train)
    return {
        "revision": REVISION, "sha256": FILE_SHA256, "hash_buckets": list(BUCKETS), "cohort_users": len(seen),
        "cutoff": CUTOFF, "history_window_seconds": HORIZON, "seed": SEED, "bootstrap_repeats": REPEATS,
        "min_candidates": MIN_CANDIDATES, "train_n_l_by_duration_and_history": train.tolist(),
        "train_scores_a_b_c": [score.tolist() for score in scores], "artist_mapping": artist_profile,
        "audit": dict(audit), "test": evaluate(users, scores),
        "fresh_signals": signal_summary(audit["signals_with_other_recommended_start"], delays),
        "fresh_signals_with_catalog_alternative": signal_summary(
            audit["signals_with_catalog_alternative_and_other_recommended_start"], catalog_delays),
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    policies = result["test"]["policies"]
    labels = ("A · длина", "B · весь опыт", "C · давность", "D · приоритет свежих")
    colors = ("#697d9b", "#1b4b9a", "#258373", "#bd5f30")
    figure, (levels, effects) = plt.subplots(1, 2, figsize=(11.5, 3.6), layout="constrained")
    for i, (name, label, color) in enumerate(zip(POLICIES, labels, colors, strict=True)):
        policy = policies[name]
        levels.scatter(policy["equal_user_listen_plus_pct"], i, color=color)
        bounds = policy["ci95_pp"]
        effects.hlines(i, *bounds, color=color, linewidth=2)
        effects.scatter(policy["equal_user_delta_vs_ever_pp"], i, color=color)
    effects.axvline(0, color="#505a68", linewidth=1, linestyle="--")
    levels.set(title="Listen+ в топ-3", xlabel="Доля, % · равный вес пользователя")
    effects.set(title="Разница относительно правила B", xlabel="Процентные пункты · 95% интервал")
    for axis in (levels, effects):
        axis.set(yticks=range(len(labels)), yticklabels=labels, ylim=(-.5, 3.5))
        axis.invert_yaxis()
        axis.grid(axis="x", alpha=.2)
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "artist", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.artist)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
