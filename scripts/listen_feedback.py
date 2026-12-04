"""Analyze track length, repeat frequency and feedback on an unused uid cohort."""

import argparse
import json
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id, valid_number
from listen_research import CUTOFF, REPEATS, interval, selected_rows
from listen_return import HORIZON, LAST_BIN, STRATA, standardized_pp
from yambda_profile import distribution

BUCKETS = range(25, 45)
SEED = 20261204
SOURCES = ("recommendation", "organic")


def inside(ts):
    return CUTOFF <= ts <= LAST_BIN - HORIZON


def stratum(source, duration):
    return 3 * source + int(duration >= 120) + int(duration >= 240)


def after(times, ts):
    return bisect_right(times, ts + HORIZON) - bisect_right(times, ts)


def analyze_user(rows, totals):
    pairs = defaultdict(list)
    for row in rows:
        totals["audit"]["input_rows"] += 1
        if valid_id(row[1]) and valid_id(row[2]):
            pairs[row[1]].append(row[2:])
        else:
            totals["audit"]["invalid_keys"] += 1

    contrasts = np.zeros((2, len(STRATA), 2, 2), dtype=np.int64)
    for events in pairs.values():
        distinct = sorted(set(events), key=itemgetter(0))
        totals["audit"]["exact_duplicate_extra_rows"] += len(events) - len(distinct)
        if not any(e[0] >= CUTOFF for e in distinct):
            continue
        listens, positive, negative, unlikes = [], [], [], []
        for ts, kind, source, ratio, duration in distinct:
            if ts >= CUTOFF and source in (0, 1):
                totals["late_events"][source][kind] += 1
            if kind == "listen":
                listens.append((ts, source, ratio, duration))
            elif kind == "like":
                positive.append((ts, source))
            elif kind == "dislike":
                negative.append((ts, source))
            elif kind == "unlike":
                unlikes.append(ts)

        listen_times = sorted({e[0] for e in listens})
        dislike_times = [t for t, _ in negative]
        if listens and inside(listens[0][0]):
            ts, source, ratio, duration = listens[0]
            if len(listens) > 1 and listens[1][0] == ts:
                totals["audit"]["excluded_first_listen_conflict"] += 1
            elif source in (0, 1) and valid_number(ratio) and valid_number(duration) and duration > 0:
                cell = stratum(source, duration)
                depth, seconds_scaled, flags = totals["depth"][cell]
                depth[ratio] += 1
                seconds_scaled[ratio * duration] += 1
                flags["pairs"] += 1
                flags["listen_plus"] += ratio > 50
                flags["above_100"] += ratio > 100
                flags["dislike_7d"] += after(dislike_times, ts) > 0
                flags["dislike_same_bin"] += ts in dislike_times
                returns = after(listen_times, ts)
                flags["return_7d"] += returns > 0
                flags["return_2plus_7d"] += returns >= 2
                flags["return_bins_7d"] += returns
                if ratio >= 100:
                    group = int(ratio > 100)
                    totals["frequency"][cell][group][returns] += 1
                    contrasts[0, cell, group] += (1, int(returns >= 2))
            else:
                totals["audit"]["excluded_first_listen_invalid"] += 1

        if listens and (positive or negative):
            reactions = sorted([(t, s, 0) for t, s in positive if t > listen_times[0]]
                               + [(t, s, 1) for t, s in negative if t > listen_times[0]], key=itemgetter(0))
            if reactions and inside(reactions[0][0]):
                ts, source, is_dislike = reactions[0]
                bound = bisect_left(listens, ts, key=itemgetter(0))
                prev_ts, _, _, duration = listens[bound - 1]
                if len(reactions) > 1 and reactions[1][0] == ts:
                    totals["audit"]["excluded_reaction_conflict"] += 1
                elif (bound > 1 and listens[bound - 2][0] == prev_ts) or not valid_number(duration) or duration == 0:
                    totals["audit"]["excluded_reaction_unknown_length"] += 1
                elif source in (0, 1):
                    contrasts[1, stratum(source, duration), is_dislike] += (1, int(after(listen_times, ts) > 0))

        if positive and inside(positive[0][0]):
            ts, source = positive[0]
            if (len(positive) > 1 and positive[1][0] == ts) or ts in unlikes:
                totals["audit"]["excluded_like_conflict_or_same_bin_unlike"] += 1
            elif source in (0, 1):
                totals["first_likes"][source] += 1
                if after(unlikes, ts):
                    totals["unlike_lag_bins"][source][unlikes[bisect_right(unlikes, ts)] - ts] += 1
    return contrasts


def bootstrap(counts, seed=SEED):
    rng = np.random.default_rng(seed)
    repeats = np.empty((REPEATS, counts.shape[1]))
    flattened = counts.reshape(len(counts), -1).astype(float)
    for start in range(0, REPEATS, 100):
        stop = min(start + 100, REPEATS)
        samples = rng.integers(len(counts), size=(stop - start, len(counts)))
        weights = np.zeros(samples.shape)
        np.add.at(weights, (np.arange(len(samples))[:, None], samples), 1)
        sums = (weights @ flattened).reshape((-1, *counts.shape[1:]))
        repeats[start:stop] = standardized_pp(sums)
    return [interval(values) for values in repeats.T]


def frequency_summary(hist):
    n = sum(hist.values())
    return {
        "pairs": n, "zero": hist[0], "one": hist[1],
        "two_to_four": sum(hist[i] for i in range(2, 5)),
        "five_or_more": sum(count for value, count in hist.items() if value >= 5),
        "mean": sum(value * count for value, count in hist.items()) / n if n else None,
    }


def experiment(path):
    totals = {
        "audit": Counter(), "late_events": [Counter(), Counter()],
        "depth": [(Counter(), Counter(), Counter()) for _ in STRATA],
        "frequency": [[Counter(), Counter()] for _ in STRATA],
        "first_likes": [0, 0], "unlike_lag_bins": [Counter(), Counter()],
    }
    users = []
    seen = set()
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("The pinned input must have contiguous rows for each uid")
        seen.add(uid)
        if (counts := analyze_user(rows, totals)).any():
            users.append(counts)
    counts = np.stack(users)
    freqs, feedback = counts.sum(axis=0)
    freq_ci, feedback_ci = bootstrap(counts)
    return {
        "revision": REVISION, "sha256": FILE_SHA256, "buckets": list(BUCKETS),
        "cohort_users": len(seen), "bootstrap_seed": SEED, "bootstrap_repeats": REPEATS,
        "cutoff": CUTOFF, "horizon_seconds": HORIZON, "audit": totals["audit"],
        "length_depth": {
            key: {**flags, "ratio_pct": distribution(depth), "estimated_seconds_x100": distribution(seconds)}
            for key, (depth, seconds, flags) in zip(STRATA, totals["depth"], strict=True)
        },
        "repeat_frequency": {
            "by_stratum": {key: [frequency_summary(hist) for hist in row]
                           for key, row in zip(STRATA, totals["frequency"], strict=True)},
            "overall": [frequency_summary(sum((row[i] for row in totals["frequency"]), Counter())) for i in range(2)],
            "standardized_gap_2plus_pp": float(standardized_pp(freqs)), **freq_ci,
        },
        "return_after_feedback": {
            "by_stratum": dict(zip(STRATA, feedback.tolist(), strict=True)),
            "overall_like_dislike": feedback.sum(axis=0).tolist(),
            "standardized_gap_dislike_minus_like_pp": float(standardized_pp(feedback)), **feedback_ci,
        },
        "reactions": {
            source: {
                "all_late_events": totals["late_events"][i], "first_likes": totals["first_likes"][i],
                "unlikes_7d": sum(lags.values()),
                "lag_seconds": distribution(lags),
                "within_30s": sum(value for key, value in lags.items() if key <= 30),
                "within_60s": sum(value for key, value in lags.items() if key <= 60),
                "within_1h": sum(value for key, value in lags.items() if key <= 3600),
            }
            for i, (source, lags) in enumerate(zip(SOURCES, totals["unlike_lag_bins"], strict=True))
        },
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(2, 2, figsize=(11, 7), layout="constrained")
    labels = ("Рекомендации", "Самостоятельный выбор")
    colors = ("#355bc0", "#bd5f30")
    length_ticks = ["<120 с", "120–239 с", "≥240 с"]
    depth = list(result["length_depth"].values())
    for i, (label, color) in enumerate(zip(labels, colors, strict=True)):
        cells = depth[3 * i:3 * i + 3]
        axes[0, 0].plot(length_ticks, [c["ratio_pct"]["median"] for c in cells], "o-", color=color, label=label)
        axes[0, 1].plot(length_ticks, [c["estimated_seconds_x100"]["median"] / 100 for c in cells], "o-", color=color)
        reactions = result["reactions"][SOURCES[i]]
        values = [reactions[key] / reactions["unlikes_7d"] * 100 for key in ("within_30s", "within_60s", "within_1h")]
        axes[1, 1].plot(["30 с", "1 мин", "1 час"], values, "o-", color=color, label=label)
    axes[0, 0].set(title="Медианный процент прослушивания", ylabel="Процент от длины")
    axes[0, 1].set(title="Медианное расчётное время звучания", ylabel="Секунды")
    axes[0, 0].legend(frameon=False)
    axes[1, 1].set(title="Когда отменяли лайк", ylabel="% среди отмен за 7 суток", ylim=(0, 100))
    axes[1, 1].legend(frameon=False)
    base = np.zeros(2)
    freq = result["repeat_frequency"]["overall"]
    for key, label, color in (
        ("zero", "0", "#a8b4c7"), ("one", "1", "#698ec7"),
        ("two_to_four", "2–4", "#355bc0"), ("five_or_more", "5+", "#233c79"),
    ):
        heights = np.array([100 * group[key] / group["pairs"] for group in freq])
        axes[1, 0].bar(["Ровно 100%", "Выше 100%"], heights, bottom=base, color=color, label=label)
        base += heights
    axes[1, 0].set(title="Сколько раз слушали снова за 7 суток", ylabel="% первых прослушиваний", ylim=(0, 100))
    axes[1, 0].legend(title="Следующих бинов", ncols=4, frameon=False, loc="lower center")
    for axis in axes.flat:
        axis.grid(axis="y", alpha=.2)
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
