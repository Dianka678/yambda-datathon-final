"""Measure artist follow-up timing and recommendation starts after audio shifts."""

import argparse
import json
from collections import Counter, defaultdict
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_album_signal import DEPTHS, catalog_pairs, observe, record_followups
from listen_artist_rerank import DAY, WARMUP
from listen_catalog import label_for, single_labels, usable
from listen_dislike_diagnostics import BUCKETS, length_band, load_audio
from listen_research import REPEATS, selected_rows
from listen_return import LAST_BIN
from listen_weekly_adaptation import bootstrap_mean
from yambda_audio_sample import GROUPS

HOUR = 3600
SEED = 20261211
LAG_HOURS = (1, 6, 24, 72, 168)
SWITCH_LABELS = ("through_30m", "30m_to_6h", "6h_to_24h")
AGE_LABELS = ("through_1h", "1h_to_6h", "6h_to_24h", "24h_to_72h")


def classify_shift(old, new):
    if old >= .45 and old - new >= .15:
        return 0
    if new >= .45 and new - old >= .15:
        return 1
    return 2


def audio_user(rows, lookup, vectors, audit):
    shifts = np.zeros((3, 3, 3, 2), dtype=np.int64)
    ages = np.zeros((4, 3, 2), dtype=np.int64)
    prior_organic, context, shift = None, None, None
    observed_kinds = set()
    listens = (row for row in rows if row[3] == "listen" and valid_id(row[1]) and valid_id(row[2]))
    for ts, chunk in groupby(listens, key=itemgetter(2)):
        events = defaultdict(set)
        for _, item, _, _, source, ratio, length in chunk:
            events[item].add((source, ratio, length))

        organic = []
        for item, records in events.items():
            if len(records) != 1:
                if any(source == 1 for source, _, _ in records):
                    organic.append((item, -1))
                continue
            source, ratio, length = next(iter(records))
            if source == 1:
                organic.append((item, label_for(lookup, item)))
            if source != 0 or not usable((ts, "listen", source, ratio, length)) or ts < WARMUP:
                continue
            if context is None or ts - context[0] > 3 * DAY:
                continue
            index = label_for(lookup, item)
            if index < 0:
                continue
            elapsed = ts - context[0]
            vector = vectors[index]
            similarity = float(vector @ context[1])
            age = int(elapsed > HOUR) + int(elapsed > 6 * HOUR) + int(elapsed > DAY)
            similarity_band = 2 if similarity >= .50 else (0 if similarity < .35 else 1)
            plus = int(ratio > 50)
            ages[age, similarity_band] += (1, plus)
            if shift is not None and ts - shift[0] <= DAY:
                since = ts - shift[0]
                bucket = int(since > HOUR / 2) + int(since > 6 * HOUR)
                kind = classify_shift(float(vector @ shift[1]), similarity)
                shifts[bucket, length_band(length), kind] += (1, plus)
                if not observed_kinds:
                    audit["shifts_with_recommendation_start"] += 1
                if kind not in observed_kinds:
                    audit[("shifts_with_old_start", "shifts_with_new_start", "shifts_with_other_start")[kind]] += 1
                    observed_kinds.add(kind)

        # Apply the current bin's organic changes only after classifying its recommendations.
        if not organic:
            continue
        if len(organic) != 1 or organic[0][1] < 0:
            prior_organic = None
            continue
        item, index = organic[0]
        if prior_organic is not None:
            earlier_ts, earlier_item, previous_index = prior_organic
            if item != earlier_item and ts - earlier_ts <= HOUR:
                previous, current = vectors[previous_index], vectors[index]
                if previous @ current >= .50:
                    center = previous + current
                    center /= np.linalg.norm(center)
                    audit["coherent_contexts"] += 1
                    shift = None
                    if (context is not None and WARMUP <= ts <= LAST_BIN - DAY and earlier_ts > context[0]
                            and ts - context[0] <= 3 * DAY and context[1] @ center <= .35):
                        shift = (ts, context[1])
                        audit["observed_context_shifts"] += 1
                        observed_kinds.clear()
                    context = (ts, center)
        prior_organic = (ts, item, index)
    return shifts, ages


def matched_effect(counts):
    cells = counts[:, :, :2]
    eligible = (cells[..., 0] > 0).all(axis=2)
    if not eligible.any():
        return None
    n, l = np.moveaxis(cells[eligible], -1, 0)
    shares = l / n
    return float(np.average(100 * (shares[:, 0] - shares[:, 1]), weights=n[:, 0]))


def group_metrics(counts, labels):
    return {label: {"n": int(n), "listen_plus": int(l), "share": float(l / n) if n else None}
            for label, (n, l) in zip(labels, counts, strict=True)}


def timing_curves(continuation, delays):
    output = {}
    for index, depth in enumerate(DEPTHS):
        total = continuation[index]["eligible_signals"]
        output[depth] = {"eligible_signals": total}
        for label in ("same_artist", "same_album"):
            values = np.asarray(delays[index, label])
            output[depth][label] = {
                "cumulative_counts": [int(np.count_nonzero(values <= hour * HOUR)) for hour in LAG_HOURS],
                "median_seconds_among_observed": float(np.median(values)) if len(values) else None,
            }
    return output


def experiment(path, artist_path, album_path, audio_path):
    artists, artist_profile = single_labels(artist_path, "artist_id")
    albums, album_profile = single_labels(album_path, "album_id")
    catalog, radix = catalog_pairs(artists, albums)
    lookup, vectors = load_audio(audio_path)
    seen, delay_audit, audio_audit = set(), Counter(), Counter()
    followups, delays = [Counter(), Counter()], defaultdict(list)
    shift_totals = np.zeros((3, 3, 3, 2), dtype=np.int64)
    age_totals = np.zeros((4, 3, 2), dtype=np.int64)
    effects, shift_users = [], 0
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("Expected contiguous rows by uid")
        seen.add(uid)
        events = list(rows)
        _, state = observe(events, artists, albums, delay_audit, measure_completion=False)
        record_followups(state, catalog, radix, followups, delays)
        shift_counts, age_counts = audio_user(events, lookup, vectors, audio_audit)
        shift_totals += shift_counts
        age_totals += age_counts
        shift_users += bool(shift_counts.any())
        if (effect := matched_effect(shift_counts)) is not None:
            effects.append(effect)
    estimates = np.array(effects)
    shift_groups = ("old_context", "new_context", "other")
    return {
        "revision": REVISION, "file_sha256": FILE_SHA256, "cohort_users": len(seen), "hash_buckets": list(BUCKETS),
        "artist_mapping": artist_profile, "album_mapping": album_profile, "audio_sample_sha256": file_digest(audio_path),
        "audio_track_count": len(vectors), "audio_row_groups": GROUPS, "delay_hours": LAG_HOURS,
        "timing": timing_curves(followups, delays), "delay_audit": dict(delay_audit),
        "audio": {
            "audit": dict(audio_audit), "users_with_starts_after_shift": shift_users,
            "starts_after_shift": group_metrics(shift_totals.sum(axis=(0, 1)), shift_groups),
            "starts_after_shift_by_time": {label: group_metrics(counts, shift_groups)
                                           for label, counts in zip(SWITCH_LABELS, shift_totals.sum(axis=1), strict=True)},
            "paired_users": len(estimates),
            "equal_user_old_minus_new_pp": float(estimates.mean()) if len(estimates) else None,
            **(bootstrap_mean(estimates[:, None], seed=SEED)[0] if len(estimates) else {}),
            "last_context_age": {label: group_metrics(counts, ("low", "middle", "high"))
                                 for label, counts in zip(AGE_LABELS, age_totals, strict=True)},
        },
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, (delay, shift) = plt.subplots(1, 2, figsize=(12, 4.4), layout="constrained")
    for depth, name, linestyle in (
        ("above_half", "Исходное >50%", "-"), ("at_most_half", "Исходное ≤50%", "--"),
    ):
        cell = result["timing"][depth]
        for group, label, color in (
            ("same_artist", "Артист", "#355bc0"), ("same_album", "Альбом", "#bd5f30"),
        ):
            shares = 100 * np.array(cell[group]["cumulative_counts"]) / cell["eligible_signals"]
            delay.plot(result["delay_hours"], shares, marker="o", linestyle=linestyle, color=color, label=f"{label} · {name}")
    delay.set_xscale("log")
    delay.set(xticks=LAG_HOURS, xticklabels=["1 ч", "6 ч", "24 ч", "3 сут", "7 сут"],
              ylabel="% исходных эпизодов", title="Первый другой трек из рекомендаций")
    delay.legend(frameon=False, fontsize=8)
    times = result["audio"]["starts_after_shift_by_time"]
    x = np.arange(3)
    for i, (group, label, color) in enumerate((
        ("old_context", "Ближе к прежнему", "#bd5f30"), ("new_context", "Ближе к новому", "#355bc0"),
    )):
        shares = [100 * counts[group]["n"] / sum(c["n"] for c in counts.values()) if any(c["n"] for c in counts.values()) else 0
                  for counts in times.values()]
        shift.bar(x + (i - .5) * .34, shares, width=.32, color=color, label=label)
    shift.set(xticks=x, xticklabels=["До 30 мин", "30 мин–6 ч", "6–24 ч"],
              ylabel="% стартов с эмбеддингами", title="Звучание после смены выбора")
    shift.legend(frameon=False)
    for axis in (delay, shift):
        axis.grid(axis="y", alpha=.2)
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "artist", "album", "audio-sample", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.artist, args.album, args.audio_sample)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
