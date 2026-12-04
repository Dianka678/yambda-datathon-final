"""Replay one optional top-three slot for a recently self-chosen artist."""

import argparse
import json
from collections import Counter
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest
from listen_artist_rerank import BUCKETS, TOP, break_tie, fit_scores, user_candidates
from listen_catalog import single_labels
from listen_research import CUTOFF, REPEATS, selected_rows
from listen_weekly_adaptation import bootstrap_mean

SEED = 20261209


def rank_one_slot(uid, candidates, length_scores):
    ordered = sorted(candidates, key=lambda c: (length_scores[c.length_group], break_tie(uid, c.item)), reverse=True)
    baseline = ordered[:TOP]
    if any(c.fresh_24h for c in baseline):
        return baseline, baseline
    choice = next((c for c in ordered[TOP:] if c.fresh_24h), None)
    return baseline, baseline[:-1] + [choice] if choice is not None else baseline


def list_metrics(ranking):
    fresh = sum(c.fresh_24h for c in ranking)
    return (sum(c.listen_plus for c in ranking), sum(c.disliked for c in ranking),
            fresh, len({c.artist for c in ranking}), int(fresh > 0))


def describe(counts, days, rates):
    slots = days * TOP
    names = ("length_baseline", "one_slot")
    return {
        name: {
            "listen_plus": int(l), "listen_plus_pct": float(100 * l / slots),
            "equal_user_listen_plus_pct": float(rates[:, i].mean()),
            "dislikes": int(d), "dislikes_per_1000": float(1000 * d / slots),
            "fresh_artist_slots": int(fresh), "fresh_artist_slot_share": float(fresh / slots),
            "mean_distinct_artists": float(artists / days),
            "days_with_fresh_artist": int(day_with_fresh),
        }
        for i, (name, (l, d, fresh, artists, day_with_fresh)) in enumerate(zip(names, counts, strict=True))
    }


def evaluate(users, length_scores):
    totals = np.zeros((2, 5), dtype=np.int64)
    changed_totals = np.zeros_like(totals)
    rates, changed_rates = [], []
    days = changed = 0
    improved = declined = 0
    for uid, groups in users:
        user = np.zeros_like(totals)
        user_changes = np.zeros_like(totals)
        changes = 0
        for candidates in groups:
            baseline, variant = rank_one_slot(uid, candidates, length_scores)
            counts = np.array((list_metrics(baseline), list_metrics(variant)))
            user += counts
            if baseline[-1].item != variant[-1].item:
                user_changes += counts
                changes += 1
                improved += counts[1, 0] > counts[0, 0]
                declined += counts[1, 0] < counts[0, 0]
        totals += user
        days += len(groups)
        rates.append(100 * user[:, 0] / (TOP * len(groups)))
        if changes:
            changed += changes
            changed_totals += user_changes
            changed_rates.append(100 * user_changes[:, 0] / (TOP * changes))

    full = np.stack(rates)
    paired = (full[:, 1] - full[:, 0])[:, None]
    result = {
        "users": len(full), "days": days, "slots_per_rule": TOP * days,
        "policies": describe(totals, days, full),
        "equal_user_delta_pp": float(paired.mean()), **bootstrap_mean(paired, seed=SEED)[0],
        "changed_days": changed, "days_improved": int(improved), "days_declined": int(declined),
    }
    if changed:
        subset = np.stack(changed_rates)
        differences = (subset[:, 1] - subset[:, 0])[:, None]
        result["changed_subset"] = {
            "users": len(subset), "days": changed,
            "policies": describe(changed_totals, changed, subset),
            "equal_user_delta_pp": float(differences.mean()), **bootstrap_mean(differences, seed=SEED)[0],
        }
    return result


def experiment(path, artist_file):
    artists, profile = single_labels(artist_file, "artist_id")
    artist_sizes = np.bincount(artists[artists >= 0])
    audit, train = Counter(), np.zeros((3, 3, 2), dtype=np.int64)
    users = []
    seen = set()
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("The pinned input must have contiguous rows by uid")
        seen.add(uid)
        days, _, _ = user_candidates(rows, artists, train, audit, artist_sizes)
        if days:
            users.append((uid, days))
    baseline, _, _ = fit_scores(train)
    return {"revision": REVISION, "sha256": FILE_SHA256, "cutoff": CUTOFF, "artist_mapping": profile,
            "length_scores": baseline.tolist(), "seed": SEED, "bootstrap_repeats": REPEATS,
            "audit": dict(audit), **evaluate(users, baseline)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "artist", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.artist)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
