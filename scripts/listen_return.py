"""Measure seven-day return after the first observed complete listen."""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import EVENT_TYPES, FILE_SHA256, REVISION, file_digest, valid_id, valid_number
from listen_research import CUTOFF, REPEATS, interval, selected_rows

BUCKETS = range(5, 25)
LAST_BIN = 26_000_000
HORIZON = 7 * 24 * 60 * 60
SEED = 20261203
LENGTHS = ("lt120", "120_to_lt240", "ge240")
STRATA = [f"{source}_{length}" for source in ("recommendation", "organic") for length in LENGTHS]


@dataclass(slots=True)
class FirstListen:
    timestamp: int
    source: int
    ratio: int
    duration: int
    duplicate: bool = False
    conflict: bool = False
    returned: bool = False


def summarize_user(rows, audit):
    first_by_item = {}
    undated_items = set()
    seen = set()
    current_bin = None
    for row in rows:
        _, item, ts, kind, source, ratio, duration = row
        audit["input_rows"] += 1
        if valid_id(ts) and current_bin is not None and ts < current_bin:
            raise ValueError("The pinned input must be ordered by uid and timestamp")
        if ts != current_bin:
            seen.clear()
            current_bin = ts
        if not valid_id(item) or kind not in EVENT_TYPES or not valid_id(ts):
            audit["rows_missing_or_invalid_keys"] += 1
            if kind == "listen" and valid_id(item) and not valid_id(ts):
                undated_items.add(item)
            continue
        first = first_by_item.get(item)
        if row in seen:
            audit["duplicate_extra_rows"] += 1
            if kind == "listen":
                audit["duplicate_extra_listen_rows"] += 1
                if first.timestamp == ts:
                    first.duplicate = True
            continue
        seen.add(row)
        if kind != "listen":
            continue
        if first is None:
            first_by_item[item] = FirstListen(ts, source, ratio, duration)
        elif ts == first.timestamp:
            first.conflict = True
        elif ts <= first.timestamp + HORIZON:
            first.returned = True

    counts = np.zeros((2, len(STRATA), 2, 2), dtype=np.int64)
    for item, first in first_by_item.items():
        if not CUTOFF <= first.timestamp <= LAST_BIN - HORIZON:
            continue
        audit["first_pairs_with_full_followup"] += 1
        if first.conflict or item in undated_items:
            audit["excluded_conflict_or_undated"] += 1
            continue
        if first.source not in (0, 1) or not valid_number(first.ratio) or not valid_number(first.duration) or first.duration == 0:
            audit["excluded_unknown_or_invalid_index_fields"] += 1
            continue
        if first.ratio < 100:
            audit["excluded_under_100"] += 1
            continue
        stratum = 3 * first.source + int(first.duration >= 120) + int(first.duration >= 240)
        group = int(first.ratio > 100)
        result = (1, int(first.returned))
        counts[0, stratum, group] += result
        if first.duplicate:
            audit["eligible_pairs_recovered_by_exact_deduplication"] += 1
        else:
            counts[1, stratum, group] += result
    return counts


def standardized_pp(counts):
    control_n, control_y = np.moveaxis(counts[..., 0, :], -1, 0)
    exposed_n, exposed_y = np.moveaxis(counts[..., 1, :], -1, 0)
    control_rate = np.divide(control_y, control_n, out=np.zeros_like(control_n, dtype=float), where=control_n > 0)
    total = exposed_n.sum(axis=-1)
    valid = (total > 0) & ~((exposed_n > 0) & (control_n == 0)).any(axis=-1)
    return np.divide(100 * (exposed_y - exposed_n * control_rate).sum(axis=-1), total,
                     out=np.full(np.shape(total), np.nan), where=valid)


def describe(counts):
    def group(values):
        n, y = map(int, values)
        return {"n": n, "returns": y, "share": y / n if n else None}

    cells = []
    for label, row in zip(STRATA, counts, strict=True):
        control, exposed = group(row[0]), group(row[1])
        gap = 100 * (exposed["share"] - control["share"]) if control["n"] and exposed["n"] else None
        cells.append({"stratum": label, "exact_100": control, "above_100": exposed, "gap_pp": gap})
    control, exposed = [group(values) for values in counts.sum(axis=0)]
    adjusted = float(standardized_pp(counts))
    crude = 100 * (exposed["share"] - control["share"]) if control["n"] and exposed["n"] else None
    return {
        "exact_100": control, "above_100": exposed,
        "crude_gap_pp": crude, "standardized_gap_pp": adjusted if np.isfinite(adjusted) else None, "strata": cells,
    }


def experiment(path):
    audit = Counter(dict.fromkeys((
        "input_rows", "rows_missing_or_invalid_keys", "duplicate_extra_rows", "duplicate_extra_listen_rows",
        "first_pairs_with_full_followup", "excluded_conflict_or_undated", "excluded_unknown_or_invalid_index_fields",
        "excluded_under_100", "eligible_pairs_recovered_by_exact_deduplication",
    ), 0))
    seen_users = set()
    per_user = []
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen_users:
            raise ValueError("The pinned input must have contiguous rows for each uid")
        seen_users.add(uid)
        counts = summarize_user(rows, audit)
        if counts.any():
            per_user.append(counts)
    per_user = np.stack(per_user)
    clean, strict = per_user.sum(axis=0)
    rng = np.random.default_rng(SEED)
    repeats = np.empty(REPEATS)
    clean_counts = per_user[:, 0]
    for start in range(0, REPEATS, 100):
        stop = min(start + 100, REPEATS)
        samples = rng.integers(len(per_user), size=(stop - start, len(per_user)))
        repeats[start:stop] = standardized_pp(clean_counts[samples].sum(axis=1))
    return {
        "revision": REVISION, "file_sha256": FILE_SHA256, "first_bin": CUTOFF, "last_bin": LAST_BIN,
        "horizon_seconds": HORIZON, "uid_hash_buckets": list(BUCKETS), "cohort_users": len(seen_users),
        "eligible_users": len(per_user), "bootstrap_seed": SEED, "bootstrap_repeats": REPEATS,
        "group_users": {
            key: int(np.count_nonzero(clean_counts[:, :, index, 0].sum(axis=1)))
            for index, key in enumerate(("exact_100", "above_100"))
        },
        "audit": dict(audit), "clean": {**describe(clean), **interval(repeats)}, "strict_r1": describe(strict),
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    clean = result["clean"]
    figure, (rates, effect) = plt.subplots(1, 2, figsize=(10.5, 3.8), layout="constrained")
    values = [100 * clean[group]["share"] for group in ("exact_100", "above_100")]
    bars = rates.barh(["Ровно 100%", "Выше 100%"], values, color=["#697d9b", "#355bc0"], height=.55)
    rates.bar_label(bars, labels=[f"{value:.2f}%".replace(".", ",") for value in values], padding=5)
    rates.set(xlabel="Доля возвратов, %", title="Возврат к треку за 7 суток", xlim=(0, max(values) + 7))

    bounds = clean["ci95_pp"]
    center = clean["standardized_gap_pp"]
    effect.axvline(0, color="#505b6c", linestyle="--", linewidth=1)
    if bounds:
        effect.hlines(0, *bounds, color="#355bc0", linewidth=2.2)
    if center is not None:
        effect.scatter(center, 0, color="#355bc0", zorder=3)
        label = f"{center:+.2f}".replace(".", ",") + " п. п."
        effect.annotate(label, (center, 0), xytext=(0, 12), textcoords="offset points", ha="center")
    effect.set(title="Разница с учётом источника и длины", xlabel="Разница долей, п. п. (95% интервал)",
               yticks=[], ylim=(-.5, .5))
    for axis in (rates, effect):
        axis.grid(axis="x", alpha=.2)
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
