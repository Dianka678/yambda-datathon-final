"""Measure two-day continuation after unusual and habitual audio bursts."""

import argparse
import json
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_artist_rerank import DAY, WARMUP
from listen_catalog import label_for, usable
from listen_dislike_diagnostics import BUCKETS, load_audio
from listen_research import CUTOFF, REPEATS, selected_rows
from listen_return import LAST_BIN
from listen_weekly_adaptation import bootstrap_mean
from yambda_audio_sample import GROUPS

SEED = 20261212
HOUR = 3600
SIMILARITY = .50
PERIODS = ("early", "late")
TASTES = ("rare", "habitual")
ORG_N, ORG_MATCHED_PLUS, REC_MATCHED_N, REC_MATCHED_PLUS = range(4)


@dataclass(slots=True)
class Episode:
    start: int
    period: int
    taste: int
    center: np.ndarray
    counts: np.ndarray = field(default_factory=lambda: np.zeros((2, 4), dtype=np.int64))


def classify_history(history, before, center, vectors):
    recent = [row for row in history if before - WARMUP <= row[0] < before]
    if len(recent) < 12 or len({ts // DAY for ts, _, _ in recent}) < 5:
        return "insufficient_history"
    deep_history = [(ts, index) for ts, index, plus in recent if plus]
    if not deep_history:
        return "rare"
    indices = [index for _, index in deep_history]
    similarities = vectors[indices] @ center
    days = {ts // DAY for (ts, _), similarity in zip(deep_history, similarities, strict=True)
            if similarity >= SIMILARITY}
    if not days:
        return "rare"
    return "habitual" if len(days) >= 3 else "intermediate"


def collect_user(rows, lookup, vectors, audit):
    episodes = []
    previous, active = None, None
    history = deque()

    def listen_rows():
        for row in rows:
            audit["input_rows"] += 1
            if row[3] == "listen" and valid_id(row[1]) and valid_id(row[2]):
                yield row

    for ts, chunk in groupby(listen_rows(), key=itemgetter(2)):
        if active is not None and ts > active.start + 2 * DAY:
            active = None
        events = {}
        for _, item, _, _, source, ratio, duration in chunk:
            choice = (source, ratio, duration)
            choices = events.setdefault(item, set())
            audit["exact_duplicate_listen_copies"] += choice in choices
            choices.add(choice)
        organic = []
        for item, choices in events.items():
            if len(choices) != 1:
                if any(source == 1 for source, _, _ in choices):
                    organic.append((item, -1, False))
                audit["conflicting_item_bins"] += 1
                continue
            source, ratio, length = next(iter(choices))
            valid = usable((ts, "listen", source, ratio, length))
            index = label_for(lookup, item) if valid and (source == 1 or active is not None) else -1
            plus = valid and ratio > 50
            if source == 1:
                organic.append((item, index, plus))
            if active is None or index < 0:
                continue
            day = int(ts - active.start > DAY)
            similar = vectors[index] @ active.center >= SIMILARITY
            if source == 1:
                active.counts[day, ORG_N] += 1
                active.counts[day, ORG_MATCHED_PLUS] += similar and plus
            elif source == 0 and similar:
                active.counts[day, REC_MATCHED_N] += 1
                active.counts[day, REC_MATCHED_PLUS] += plus

        # First evaluate recommendations in this bin, then expose the organic signal.
        for _, index, plus in organic:
            if index >= 0:
                history.append((ts, index, plus))
        if not organic:
            continue
        if len(organic) != 1 or organic[0][1] < 0 or not organic[0][2]:
            previous = None
            continue
        item, index, _ = organic[0]
        if active is None and previous is not None:
            before, prior_item, prior_index = previous
            complete_early = ts + 2 * DAY < CUTOFF
            complete_late = CUTOFF <= ts <= LAST_BIN - 2 * DAY
            if (before >= WARMUP and (complete_early or complete_late) and prior_item != item
                    and ts - before <= HOUR and vectors[prior_index] @ vectors[index] >= SIMILARITY):
                audit["eligible_pairs_before_history_classification"] += 1
                center = vectors[prior_index] + vectors[index]
                center /= np.linalg.norm(center)
                while history and history[0][0] < before - WARMUP:
                    history.popleft()
                taste = classify_history(history, before, center, vectors)
                audit[f"burst_{taste}"] += 1
                if taste in TASTES:
                    active = Episode(ts, int(complete_late), TASTES.index(taste), center)
                    episodes.append(active)
        previous = (ts, item, index)
    return episodes


def episode_metric(episode, metric):
    counts = episode.counts
    if metric == "organic" and (counts[:, ORG_N] > 0).all():
        return 100.0 * (counts[:, ORG_MATCHED_PLUS] > 0)
    if metric == "recommendation" and (counts[:, REC_MATCHED_N] > 0).all():
        return 100.0 * counts[:, REC_MATCHED_PLUS] / counts[:, REC_MATCHED_N]
    return None


def paired_user(episodes, metric):
    periods = [[[], []], [[], []]]
    for episode in episodes:
        values = episode_metric(episode, metric)
        if values is not None:
            periods[episode.period][episode.taste].append(values)
    matches = {}
    for i, (rare, habitual) in enumerate(periods):
        if rare and habitual:
            matches[i] = (np.array([np.mean(rare, axis=0), np.mean(habitual, axis=0)]), len(rare), len(habitual))
    if matches:
        values, rare_n, habitual_n = zip(*matches.values(), strict=True)
        matches["combined"] = (np.average(values, axis=0, weights=rare_n), sum(rare_n), sum(habitual_n))
    return matches


def describe_matched(rows):
    if not rows:
        return {"users": 0}
    statistics, rare_n, habitual_n = zip(*rows, strict=True)
    values = np.stack(statistics)
    drops = values[..., 0] - values[..., 1]
    excess_drop = drops[:, 0] - drops[:, 1]
    result = {
        "users": len(rows), "rare_episodes": sum(rare_n), "habitual_episodes": sum(habitual_n),
        "rare_day1_day2_pct": values[:, 0].mean(axis=0).tolist(),
        "habitual_day1_day2_pct": values[:, 1].mean(axis=0).tolist(),
        "rare_minus_habitual_drop_pp": float(excess_drop.mean()),
    }
    if len(rows) > 1:
        result.update(bootstrap_mean(excess_drop[:, None], seed=SEED)[0])
    return result


def raw_counts(episodes, totals):
    for episode in episodes:
        row = totals[episode.period][episode.taste]
        counts = episode.counts
        row["bursts"] += 1
        row["both_days_organic_observed"] += int((counts[:, ORG_N] > 0).all())
        row["both_days_similar_recommendation_observed"] += int((counts[:, REC_MATCHED_N] > 0).all())
        for index, data in enumerate(counts, start=1):
            prefix = f"day{index}_"
            row[prefix + "any_organic_observed"] += int(data[ORG_N] > 0)
            row[prefix + "any_similar_organic_listen_plus"] += int(data[ORG_MATCHED_PLUS] > 0)
            row[prefix + "any_similar_recommendation_observed"] += int(data[REC_MATCHED_N] > 0)
            row[prefix + "similar_recommendation_starts"] += int(data[REC_MATCHED_N])
            row[prefix + "similar_recommendation_listen_plus"] += int(data[REC_MATCHED_PLUS])


def experiment(path, audio_path):
    lookup, vectors = load_audio(audio_path)
    audit, seen = Counter(), set()
    totals = [[Counter(), Counter()] for _ in PERIODS]
    paired = {key: defaultdict(list) for key in ("organic", "recommendation")}
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("Expected contiguous rows by uid")
        seen.add(uid)
        episodes = collect_user(rows, lookup, vectors, audit)
        raw_counts(episodes, totals)
        for metric, data in paired.items():
            for key, result in paired_user(episodes, metric).items():
                data[key].append(result)
    keys = (0, 1, "combined")
    return {
        "revision": REVISION, "file_sha256": FILE_SHA256, "cohort_users": len(seen), "hash_buckets": list(BUCKETS),
        "audio_sample_sha256": file_digest(audio_path), "audio_row_groups": GROUPS,
        "bootstrap_seed": SEED, "bootstrap_repeats": REPEATS, "audit": dict(audit),
        "raw": {period: dict(zip(TASTES, totals[i], strict=True)) for i, period in enumerate(PERIODS)},
        "matched": {metric: {label: describe_matched(data[key])
                             for key, label in zip(keys, (*PERIODS, "combined"), strict=True)}
                    for metric, data in paired.items()},
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, (trajectory, effect) = plt.subplots(1, 2, figsize=(11.5, 4.1), layout="constrained")
    combined = result["matched"]["organic"]["combined"]
    for taste, label, color in (("rare", "Редкое", "#bd5f30"), ("habitual", "Привычное", "#355bc0")):
        if combined["users"]:
            rates = combined[f"{taste}_day1_day2_pct"]
        else:
            counts = [result["raw"][period][taste] for period in PERIODS]
            total = sum(row["bursts"] for row in counts)
            rates = [100 * sum(row[f"day{day}_any_similar_organic_listen_plus"] for row in counts) / total
                     for day in (1, 2)] if total else [0, 0]
        trajectory.plot([0, 1], rates, "o-", linewidth=2, color=color, label=label)
    trajectory.set(xticks=[0, 1], xticklabels=["0–24 ч", "24–48 ч"], ylabel="% эпизодов хотя бы с одним Listen+",
                   title="Самостоятельный выбор похожего звучания")
    trajectory.legend(frameon=False)
    for i, period in enumerate((*PERIODS, "combined")):
        item = result["matched"]["organic"][period]
        if item.get("ci95_pp"):
            effect.hlines(i, *item["ci95_pp"], color="#355bc0", linewidth=2)
        if item["users"]:
            effect.scatter(item["rare_minus_habitual_drop_pp"], i, color="#355bc0")
    effect.axvline(0, color="#515d6c", linestyle="--", linewidth=1)
    effect.set(yticks=range(3), yticklabels=["Раннее", "Позднее", "Оба окна"], ylim=(-.5, 2.5),
               xlabel="Падение у редкого минус привычное, п. п.", title="Угасает ли редкое звучание быстрее?")
    effect.invert_yaxis()
    trajectory.grid(axis="y", alpha=.2)
    effect.grid(axis="x", alpha=.2)
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "audio-sample", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.audio_sample)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
