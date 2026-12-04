"""Compare music recommendation trajectories in the same users' active weeks."""

import argparse
import json
from collections import Counter, OrderedDict, defaultdict
from itertools import groupby, islice
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import label_for, single_labels, usable
from listen_dislike_diagnostics import BUCKETS, length_band, load_audio
from listen_research import REPEATS, interval, selected_rows
from listen_return import HORIZON, LAST_BIN
from yambda_audio_sample import GROUPS

WEEK = HORIZON
EARLY = 3 * 86_400
FIRST_WEEK = 4
LAST_WEEK = LAST_BIN // WEEK - 1
MIN_LISTENS = 5
SEED = 20261207
EARLY_N, EARLY_D, EARLY_LIKE, N, L, D, KNOWN, FAMILIAR, AUDIO_N, AUDIO_SUM = range(10)
METRICS = {
    "listen_plus_pp": (L, N, 5, 100),
    "dislikes_per_1000": (D, N, 5, 1000),
    "familiar_artist_pp": (FAMILIAR, KNOWN, 3, 100),
    "audio_similarity_x100": (AUDIO_SUM, AUDIO_N, 3, 100),
}
CONTRASTS = {
    "dislikes_2plus_vs_0": (EARLY_D, 2, None),
    "dislikes_1_vs_0": (EARLY_D, 1, 1),
    "likes_2plus_vs_0": (EARLY_LIKE, 2, None),
}


def user_history(rows, artists, audio, vectors, audit):
    weeks = np.zeros((LAST_WEEK + 1, 10))
    quality = np.zeros((3, 2, 2), dtype=np.int64)
    past_organic, recent_tracks = set(), OrderedDict()
    for ts, time_rows in groupby(rows, key=itemgetter(2)):
        listens, reactions = defaultdict(set), set()
        for _, item, _, kind, source, ratio, length in time_rows:
            audit["input_rows"] += 1
            if kind == "listen" and valid_id(item):
                record = (source, ratio, length)
                audit["exact_duplicate_extra_listens"] += record in listens[item]
                listens[item].add(record)
            elif kind in ("like", "dislike") and source == 0 and valid_id(item):
                audit["exact_duplicate_extra_reactions"] += (item, kind) in reactions
                reactions.add((item, kind))
        if not valid_id(ts):
            audit["excluded_undated_bins"] += 1
            continue
        week, offset = divmod(ts, WEEK)
        early = offset < EARLY
        if week <= LAST_WEEK:
            weekly = weeks[week]
            for _, kind in reactions:
                if kind == "dislike":
                    weekly[EARLY_D if early else D] += 1
                elif early:
                    weekly[EARLY_LIKE] += 1
        for item, records in listens.items():
            if len(records) > 1:
                audit["conflicting_listen_item_bins"] += 1
                continue
            source, ratio, length = next(iter(records))
            if week > LAST_WEEK or source != 0 or not usable((ts, "listen", source, ratio, length)):
                continue
            if early:
                weekly[EARLY_N] += 1
                continue
            weekly[N] += 1
            weekly[L] += ratio > 50
            artist = label_for(artists, item)
            if artist < 0:
                continue
            familiar = int(artist in past_organic)
            weekly[KNOWN] += 1
            weekly[FAMILIAR] += familiar
            if week >= FIRST_WEEK:
                quality[length_band(length), familiar] += (1, int(ratio > 50))
            vector = label_for(audio, item)
            if vector >= 0:
                history = list(islice((recent_tracks[a] for a in reversed(recent_tracks) if a != artist), 3))
                if len(history) == 3:
                    similarity = np.max(vectors[history] @ vectors[vector])
                    weekly[AUDIO_N] += 1
                    weekly[AUDIO_SUM] += float(np.clip(similarity, -1, 1))

        # Sort IDs solely for reproducible selection among simultaneous history records.
        for item in sorted(listens):
            if any(source == 1 for source, _, _ in listens[item]):
                artist = label_for(artists, item)
                if artist >= 0:
                    past_organic.add(artist)
                    vector = label_for(audio, item)
                    if vector >= 0:
                        recent_tracks.pop(artist, None)
                        recent_tracks[artist] = vector
    return weeks, quality


def paired_weeks(weeks, trigger, lower, upper, metric):
    stat, denominator, min_n, scale = metric
    grouped = defaultdict(lambda: [[], []])
    for w in range(FIRST_WEEK, LAST_WEEK + 1):
        rows = weeks[w - 2:w + 1]
        exposure = rows[-1, trigger]
        early_n = rows[-1, EARLY_N]
        if early_n < MIN_LISTENS or (rows[:, N] < MIN_LISTENS).any() or (rows[:, denominator] < min_n).any():
            continue
        if exposure == 0:
            group = 0
        elif exposure >= lower and (upper is None or exposure <= upper):
            group = 1
        else:
            continue
        category = int(early_n >= 25) + int(early_n >= 100)
        earlier, baseline, outcome = scale * rows[:, stat] / rows[:, denominator]
        grouped[category][group].append([baseline, outcome, baseline - earlier])

    paired = np.zeros((2, 3))
    exposed = controls = 0
    for control, treated in grouped.values():
        if control and treated:
            paired += len(treated) * np.array([np.mean(control, axis=0), np.mean(treated, axis=0)])
            exposed += len(treated)
            controls += len(control)
    return (paired / exposed, exposed, controls) if exposed else None


def bootstrap_mean(values, seed=SEED):
    rng = np.random.default_rng(seed)
    resampled = []
    for start in range(0, REPEATS, 100):
        stop = min(start + 100, REPEATS)
        draws = values[rng.integers(len(values), size=(stop - start, len(values)))]
        resampled.append(draws.mean(axis=1))
    return [interval(column) for column in np.concatenate(resampled).T]


def describe_paired(values):
    if not values:
        return {"users": 0}
    groups = np.stack([summary for summary, _, _ in values])
    group_means = groups.mean(axis=0)
    changes = groups[:, :, 1] - groups[:, :, 0]
    delta = changes[:, 1] - changes[:, 0]
    pretrend = groups[:, 1, 2] - groups[:, 0, 2]
    ci, pre_ci = bootstrap_mean(np.column_stack((delta, pretrend)))
    return {
        "users": len(groups),
        "control_weeks": sum(control for _, _, control in values),
        "exposed_weeks": sum(treated for _, treated, _ in values),
        "control_baseline_outcome_pretrend": group_means[0].tolist(),
        "exposed_baseline_outcome_pretrend": group_means[1].tolist(),
        "difference_in_changes": float(delta.mean()), **ci,
        "difference_in_pretrends": float(pretrend.mean()), "pretrend_interval": pre_ci,
    }


def experiment(path, artist_file, audio_file):
    artists, artist_profile = single_labels(artist_file, "artist_id")
    audio, vectors = load_audio(audio_file)
    seen, audit = set(), Counter()
    summaries = {name: {metric: [] for metric in METRICS} for name in CONTRASTS}
    artist_totals = np.zeros((3, 2, 2), dtype=np.int64)
    artist_deltas = []
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("The pinned input must have contiguous rows by uid")
        seen.add(uid)
        weeks, quality = user_history(rows, artists, audio, vectors, audit)
        artist_totals += quality
        both = (quality[:, :, 0] > 0).all(axis=1)
        if both.any():
            matched = quality[both]
            rates = matched[:, :, 1] / matched[:, :, 0]
            artist_deltas.append(float(100 * np.average(rates[:, 1] - rates[:, 0], weights=matched[:, 1, 0])))
        for name, args in CONTRASTS.items():
            for metric, definition in METRICS.items():
                if (matched_weeks := paired_weeks(weeks, *args, definition)) is not None:
                    summaries[name][metric].append(matched_weeks)

    deltas = np.array(artist_deltas)[:, None]
    return {
        "revision": REVISION, "file_sha256": FILE_SHA256, "hash_buckets": list(BUCKETS), "cohort_users": len(seen),
        "week_seconds": WEEK, "week_indices_inclusive": [FIRST_WEEK, LAST_WEEK], "early_seconds": EARLY,
        "bootstrap_seed": SEED, "bootstrap_repeats": REPEATS, "audit": dict(audit),
        "catalog": artist_profile, "audio_items": len(vectors), "audio_row_groups": GROUPS,
        "audio_sample_sha256": file_digest(audio_file),
        "comparisons": {name: {metric: describe_paired(values) for metric, values in metrics.items()}
                        for name, metrics in summaries.items()},
        "quality_by_artist_history": {
            "source": "recommendation", "group_order": ["no_prior_organic", "prior_organic"],
            "groups_n_l": artist_totals.sum(axis=0).tolist(), "duration_groups_n_l": artist_totals.tolist(),
            "paired_users": len(deltas), "paired_familiar_minus_other_pp": float(deltas.mean()),
            **bootstrap_mean(deltas)[0],
        },
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, (trajectory, effects) = plt.subplots(1, 2, figsize=(12, 4.6), layout="constrained")
    main = result["comparisons"]["dislikes_2plus_vs_0"]["listen_plus_pp"]
    for key, label, color in (
        ("control", "0 ранних дизлайков", "#355bc0"),
        ("exposed", "2+ ранних дизлайка", "#bd5f30"),
    ):
        baseline, outcome, pretrend = main[f"{key}_baseline_outcome_pretrend"]
        trajectory.plot([0, 1, 2], [baseline - pretrend, baseline, outcome],
                        "o-", linewidth=2, color=color, label=label)
    trajectory.set(xticks=[0, 1, 2], xticklabels=["За 2 недели", "За 1 неделю", "Неделя реакции"],
                   ylabel="Listen+ в последние 4 суток, %", title="Динамика у тех же слушателей")
    trajectory.legend(frameon=False)
    comparisons = (
        ("dislikes_2plus_vs_0", "2+ дизлайка"),
        ("dislikes_1_vs_0", "1 дизлайк"),
        ("likes_2plus_vs_0", "2+ лайка"),
    )
    for row, (name, _) in enumerate(comparisons):
        metric = result["comparisons"][name]["listen_plus_pp"]
        for offset, estimate, bounds, color, label in (
            (-.14, "difference_in_changes", metric["ci95_pp"], "#bd5f30", "Основное изменение"),
            (.14, "difference_in_pretrends", metric["pretrend_interval"]["ci95_pp"], "#355bc0", "Предтренд"),
        ):
            effects.hlines(row + offset, *bounds, color=color, linewidth=2)
            effects.scatter(metric[estimate], row + offset, color=color, label=label if row == 0 else None)
    effects.axvline(0, color="#4d5561", linestyle="--", linewidth=1)
    effects.set(yticks=range(3), yticklabels=[label for _, label in comparisons],
                ylim=(-.5, 2.55), xlabel="Разность изменений Listen+, п. п.",
                title="Сравнение с неделями без реакции")
    effects.invert_yaxis()
    effects.legend(frameon=False)
    trajectory.grid(axis="y", alpha=.2)
    effects.grid(axis="x", alpha=.2)
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "artist", "audio-sample", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.artist, args.audio_sample)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
