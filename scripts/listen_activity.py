"""Test whether prior listening activity changes the observed source gap."""

import argparse
import json
from bisect import bisect_left
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import Audit, FILE_SHA256, REVISION, file_digest, valid_id, valid_number
from listen_research import CUTOFF, REPEATS, interval, selected_rows

BUCKETS = (1, 2, 3, 4)
LOOKBACK_SECONDS = 30 * 24 * 60 * 60
HIGH_ACTIVITY = 30
SEED = 20261202
CELLS = ("low_rec", "low_org", "high_rec", "high_org")


def prior_count(history, ts):
    return bisect_left(history, ts) - bisect_left(history, ts - LOOKBACK_SECONDS)


def summarize_user(rows):
    audit = Audit()
    history_keys = set()
    for row in rows:
        if row[3] != "listen":
            continue
        audit.add(row)
        if valid_id(row[1]) and valid_id(row[2]):
            history_keys.add((row[2], row[1]))

    history = sorted(ts for ts, _ in history_keys)
    counts = np.zeros((4, 2), dtype=np.int64)
    candidates = 0
    for pair, first in audit.first.items():
        if first.timestamp < CUTOFF:
            continue
        candidates += 1
        flag, ratio = first.row[4:6]
        if first.count != 1 or pair in audit.undated_pairs or flag not in (0, 1) or not valid_number(ratio):
            continue
        activity = prior_count(history, first.timestamp)
        cell = 2 * int(activity >= HIGH_ACTIVITY) + flag
        counts[cell] += (1, int(ratio > 50))
    return counts, candidates


def contrast(shares):
    return (shares[..., 2] - shares[..., 3]) - (shares[..., 0] - shares[..., 1])


def experiment(path):
    counts = []
    candidates = 0
    seen_users = set()
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen_users:
            raise ValueError("Parquet rows for each uid must be contiguous")
        seen_users.add(uid)
        user_counts, user_candidates = summarize_user(rows)
        candidates += user_candidates
        if user_counts.any():
            counts.append(user_counts)

    counts = np.stack(counts)
    n, l = counts.sum(axis=0).T
    shares = l / n
    rng = np.random.default_rng(SEED)
    repeats = np.empty(REPEATS)
    # Limit temporary array size while resampling the same uid across all cells.
    for start in range(0, REPEATS, 250):
        stop = min(start + 250, REPEATS)
        samples = rng.integers(len(counts), size=(stop - start, len(counts)))
        boot_n, boot_l = counts[samples].sum(axis=1).transpose(2, 0, 1)
        boot_shares = np.divide(boot_l, boot_n, out=np.full(boot_l.shape, np.nan), where=boot_n > 0)
        repeats[start:stop] = 100 * contrast(boot_shares)
    complete = counts[(counts[:, :, 0] > 0).all(axis=1)]
    if len(complete):
        user_pp = 100 * contrast(complete[:, :, 1] / complete[:, :, 0])
        matched_repeats = user_pp[rng.integers(len(complete), size=(REPEATS, len(complete)))].mean(axis=1)
        matched = {"users": len(complete), "contrast_pp": float(user_pp.mean()), **interval(matched_repeats)}
    else:
        matched = {"users": 0, "contrast_pp": None, **interval(np.full(REPEATS, np.nan))}
    return {
        "revision": REVISION, "file_sha256": FILE_SHA256, "cutoff": CUTOFF,
        "holdout_uid_hash_buckets": BUCKETS, "lookback_seconds": LOOKBACK_SECONDS,
        "high_activity_from": HIGH_ACTIVITY, "bootstrap_seed": SEED, "bootstrap_repeats": REPEATS,
        "cohort_users": len(seen_users), "eligible_users": len(counts), "candidates": candidates,
        "excluded_candidates": candidates - int(n.sum()),
        "cells": {
            name: {"n": int(n[i]), "l": int(l[i]), "users": int(np.count_nonzero(counts[:, i, 0])),
                   "share": float(shares[i])}
            for i, name in enumerate(CELLS)
        },
        "low_gap_pp": float(100 * (shares[0] - shares[1])),
        "high_gap_pp": float(100 * (shares[2] - shares[3])),
        "contrast_pp": float(100 * contrast(shares)), **interval(repeats),
        "matched_equal_weight": matched,
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, (levels, effects) = plt.subplots(2, 1, figsize=(9, 6), layout="constrained")
    positions = np.arange(2)
    cells = result["cells"]
    for index, (suffix, label, color) in enumerate((
        ("rec", "Рекомендации", "#355bc0"), ("org", "Самостоятельный выбор", "#bd5f30"),
    )):
        rates = [100 * cells[f"{level}_{suffix}"]["share"] for level in ("low", "high")]
        bars = levels.bar(positions + (index - .5) * .34, rates, width=.32, color=color, label=label)
        levels.bar_label(bars, fmt="%.1f%%", padding=3)
    levels.set(xticks=positions, xticklabels=["0–29 за 30 суток", "30+ за 30 суток"], ylim=(0, 85),
               ylabel="Доля Listen+, %", title="Первые прослушивания по прежней активности · контрольная когорта")
    levels.legend(frameon=False, loc="upper center", ncols=2)
    for i, (estimate, color) in enumerate(((result, "#355bc0"), (result["matched_equal_weight"], "#258373"))):
        if estimate["ci95_pp"] is not None:
            effects.hlines(i, *estimate["ci95_pp"], color=color, linewidth=2)
        if estimate["contrast_pp"] is not None:
            effects.scatter(estimate["contrast_pp"], i, color=color, zorder=3)
    effects.axvline(0, color="#4d5561", linestyle="--", linewidth=1)
    matched_users = result["matched_equal_weight"]["users"]
    effects.set(yticks=[0, 1], yticklabels=["Основная оценка", f"Равный вес · {matched_users} пользователей"],
        ylim=(-.7, 1.7),
        xlabel="Изменение разницы источников при высокой активности, п. п. (95% интервал)")
    effects.grid(axis="x", alpha=.2)
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the frozen revision")
    result = experiment(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
