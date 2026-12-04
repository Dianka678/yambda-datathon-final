"""Run early exploratory charts or the frozen late-window R2 protocol."""

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from d0_parquet_audit import (
    Audit, COLUMNS, Coverage, FILE_SHA256, REVISION, SOURCES, early_mask,
    file_digest, length_segment, source_name, uid_bucket, valid_id, valid_number,
)

CUTOFF = 22_100_000
PROTOCOL = "6b9f007d85cfc575a8210cf48efc045b302ff00d"
SEED = 20261201
REPEATS = 10_000
COLORS = ("#355bc0", "#bd5f30")
LABELS = ("Рекомендации", "Самостоятельный выбор")


def selected_rows(path, early_only, buckets=(0,), *, with_source_row=False):
    offset = 0
    for batch in pq.ParquetFile(path).iter_batches(columns=COLUMNS, batch_size=65_536):
        start = offset
        offset += batch.num_rows
        uid = batch.column("uid")
        chosen = [u for u in pc.unique(uid).to_pylist() if valid_id(u) and uid_bucket(u) in buckets]
        if not chosen:
            continue
        mask = pc.is_in(uid, value_set=pa.array(chosen, type=uid.type))
        if early_only:
            mask = pc.and_(mask, pc.fill_null(early_mask(batch.column("timestamp"), CUTOFF, pa, pc), False))
        values = batch.filter(mask).to_pydict()
        rows = zip(*(values[column] for column in COLUMNS), strict=True)
        if with_source_row:
            indices = pc.indices_nonzero(mask).to_pylist()
            yield from ((start + index, *row) for index, row in zip(indices, rows, strict=True))
        else:
            yield from rows


def describe(values):
    values = np.asarray(values, dtype=float)
    q = np.quantile(values, [0, .01, .05, .25, .5, .75, .95, .99, 1])
    lower, upper = q[3] - 1.5 * (q[5] - q[3]), q[5] + 1.5 * (q[5] - q[3])
    return {
        "n": len(values), "mean": float(values.mean()),
        **dict(zip(("min", "p01", "p05", "p25", "median", "p75", "p95", "p99", "max"), map(float, q))),
        "iqr_lower": float(lower), "iqr_upper": float(upper),
        "below_iqr": int(np.count_nonzero(values < lower)),
        "above_iqr": int(np.count_nonzero(values > upper)),
    }


def early_eda(path, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    kinds, users, items = Counter(), Counter(), Counter()
    ratios = {s: [] for s in SOURCES}
    lengths = {s: [] for s in SOURCES}
    pairs = Counter()
    flags = {s: Counter() for s in SOURCES}
    for uid, item, _, kind, flag, ratio, length in selected_rows(path, early_only=True):
        kinds[kind] += 1
        source = source_name(flag)
        if kind != "listen" or source not in SOURCES:
            continue
        users[uid] += 1
        if valid_id(item):
            items[item] += 1
            pairs[uid, item] += 1
        if valid_number(ratio):
            ratios[source].append(ratio)
            flags[source]["ratio_eq0"] += ratio == 0
            flags[source]["ratio_le5"] += ratio <= 5
            flags[source]["ratio_gt100"] += ratio > 100
            flags[source]["ratio_gt200"] += ratio > 200
            flags[source]["ratio_eq100"] += ratio == 100
        if valid_number(length) and length > 0:
            lengths[source].append(length)
            flags[source]["length_lt30"] += length < 30
            flags[source]["length_gt600"] += length > 600

    evidence = {
        "event_types": dict(kinds),
        "by_source": {
            s: {"played_ratio_pct": describe(ratios[s]), "track_length_seconds": describe(lengths[s]),
                **flags[s]} for s in SOURCES
        },
        "listens_per_active_user": describe(list(users.values())),
        "listens_per_observed_item": describe(list(items.values())),
        "listens_per_pair": describe(list(pairs.values())),
        "single_listen_pairs": sum(n == 1 for n in pairs.values()),
        "top_10pct_users_share": sum(sorted(users.values(), reverse=True)[:int(np.ceil(len(users) / 10))]) / sum(users.values()),
    }
    figure, axes = plt.subplots(2, 2, figsize=(12, 8), layout="constrained")
    figure.suptitle("Yambda · раннее окно · распределения прослушиваний", fontsize=17)
    for axis, values, denominators, bins, title, xlabel, scale in (
        (axes[0, 0], {s: [x for x in ratios[s] if x <= 100] for s in SOURCES}, ratios,
         np.r_[np.arange(0, 100, 5), 100, 101], "Процент прослушивания · от 0 до 100%", "Прослушано, %", "linear"),
        (axes[0, 1], {s: [x for x in ratios[s] if x > 100] for s in SOURCES},
         ratios, np.geomspace(101, max(map(max, ratios.values())) + 1, 35), "Правый хвост · выше 100%", "Прослушано, % · логарифмическая шкала", "log"),
        (axes[1, 0], lengths, lengths, np.linspace(0, 600, 61), "Длина трека · до 10 минут", "Длина, с", "linear"),
        (axes[1, 1], lengths, lengths, np.geomspace(min(map(min, lengths.values())), max(map(max, lengths.values())) + 1, 50),
         "Длина трека · полное распределение", "Длина, с · логарифмическая шкала", "log"),
    ):
        for source, color, label in zip(SOURCES, COLORS, LABELS, strict=True):
            counts, _ = np.histogram(values[source], bins=bins)
            axis.stairs(counts / len(denominators[source]) * 100, bins, color=color, label=label, linewidth=1.9)
        axis.set(title=title, xlabel=xlabel, ylabel="Доля listen с известным значением, %", xscale=scale)
        if scale == "log":
            axis.set_yscale("log", nonpositive="mask")
        axis.grid(alpha=.18)
    axes[0, 0].axvline(50, color="#445064", linestyle="--", linewidth=1)
    axes[0, 0].legend(frameon=False)
    figure.savefig(output / "distributions.png", dpi=150)
    plt.close(figure)

    figure, axes = plt.subplots(1, 3, figsize=(13, 4.5), layout="constrained")
    figure.suptitle("Yambda · раннее окно · активность и длинные хвосты", fontsize=16)
    for axis, counter, title, color in zip(
        axes, (users, items, pairs), ("Прослушивания на пользователя", "Прослушивания на трек", "Прослушивания на пару"),
        ("#355bc0", "#258373", "#bd5f30"), strict=True,
    ):
        levels, counts = np.unique(list(counter.values()), return_counts=True)
        axis.step(levels, np.cumsum(counts[::-1])[::-1] / counts.sum() * 100, where="pre", color=color, linewidth=2)
        axis.set(title=title, xlabel="Прослушиваний не меньше X", ylabel="Доля объектов, %", xscale="log", yscale="log")
        axis.grid(alpha=.18)
    figure.savefig(output / "activity-tails.png", dpi=150)
    plt.close(figure)
    return evidence


def group_estimates(coverage):
    groups = {}
    for source in SOURCES:
        counts = coverage.by_source[source]
        n = sum(n for n, _ in counts.values())
        l = sum(l for _, l in counts.values())
        groups[source] = {"n": n, "l": l, "users": len(counts), "share": l / n if n else None}
    return groups


def interval(values):
    values = values[np.isfinite(values)]
    return {
        "valid_repeats": len(values), "skipped_repeats": REPEATS - len(values),
        "ci95_pp": np.quantile(values, [.025, .975]).tolist() if len(values) >= .95 * REPEATS else None,
    }


def estimate(coverage):
    rec, org = (coverage.by_source[s] for s in SOURCES)
    union, paired = sorted(rec.keys() | org.keys()), sorted(rec.keys() & org.keys())
    groups = group_estimates(coverage)
    shares = [groups[s]["share"] for s in SOURCES]
    difference = 100 * (shares[0] - shares[1]) if None not in shares else None
    rng = np.random.default_rng(SEED)
    repeat = np.full(REPEATS, np.nan)
    if union:
        rows = np.array([(*rec.get(uid, (0, 0)), *org.get(uid, (0, 0))) for uid in union])
        n_rec, l_rec, n_org, l_org = rows[rng.integers(len(union), size=(REPEATS, len(union)))].sum(axis=1).T
        keep = (n_rec > 0) & (n_org > 0)
        repeat[keep] = 100 * (l_rec[keep] / n_rec[keep] - l_org[keep] / n_org[keep])
    paired_pp = np.array([100 * (rec[u][1] / rec[u][0] - org[u][1] / org[u][0]) for u in paired])
    paired_repeat = (paired_pp[rng.integers(len(paired), size=(REPEATS, len(paired)))].mean(axis=1)
                     if paired else np.full(REPEATS, np.nan))
    return {"groups": groups, "union_users": len(union), "paired_users": len(paired),
            "event_diff_pp": difference, "event_bootstrap": interval(repeat),
            "paired_diff_pp": float(paired_pp.mean()) if paired else None,
            "paired_bootstrap": interval(paired_repeat)}


def late_r2(path):
    audit = Audit()
    for row in selected_rows(path, early_only=False):
        audit.add(row)
    early, late = Coverage(), Coverage()
    thresholds = {">75": Coverage(), ">=90": Coverage()}
    segments = {key: Coverage() for key in ("lt120", "120_to_lt240", "ge240", "zero_or_unknown")}
    excluded = Counter()
    for (uid, item), first in audit.first.items():
        is_late = first.timestamp >= CUTOFF
        source = source_name(first.row[4])
        ratio, length = first.row[5:7]
        if first.count > 1 or (uid, item) in audit.undated_pairs or source not in SOURCES or not valid_number(ratio):
            if is_late:
                excluded["total"] += 1
                excluded["tied"] += first.count > 1
                excluded["undated_history"] += (uid, item) in audit.undated_pairs
                excluded["unknown_source"] += source not in SOURCES
                excluded["invalid_ratio"] += not valid_number(ratio)
            continue
        (late if is_late else early).add(source, uid, ratio > 50)
        if is_late:
            thresholds[">75"].add(source, uid, ratio > 75)
            thresholds[">=90"].add(source, uid, ratio >= 90)
            segments[length_segment(length)].add(source, uid, ratio > 50)

    early_result = estimate(early)
    expected = {"recommendation": (82_242, 56_069, 88), "organic": (51_100, 26_836, 95)}
    for source, counts in expected.items():
        got = early_result["groups"][source]
        if (got["n"], got["l"], got["users"]) != counts:
            raise ValueError(f"Early sample does not reproduce validated D0 for {source}: {got}")
    if early_result["paired_users"] != 84 or not np.isclose(early_result["paired_diff_pp"], 7.1864206336536665):
        raise ValueError("Early paired calculation differs from D0")
    return {"protocol_commit": PROTOCOL, "bootstrap_seed": SEED, "bootstrap_repeats": REPEATS,
            "early_d0_reconciled": True, "early": early_result, "late": estimate(late),
            "excluded_late_dated_candidates": dict(excluded),
            "undated_only_pairs_in_full_cohort": len(audit.undated_pairs - audit.first.keys()),
            "late_thresholds": {key: group_estimates(c) for key, c in thresholds.items()},
            "late_length_segments": {key: group_estimates(c) for key, c in segments.items()}}


def plot_r2(evidence, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots(figsize=(9, 4.3), layout="constrained")
    for i, (name, estimate_key, interval_key) in enumerate((
        ("По событиям", "event_diff_pp", "event_bootstrap"),
        ("Равный вес пользователей", "paired_diff_pp", "paired_bootstrap"),
    )):
        for j, (window, label, color) in enumerate(zip(("early", "late"), ("Ранняя разведка", "Поздняя проверка"), COLORS, strict=True)):
            result = evidence[window]
            center = result[estimate_key]
            bounds = result[interval_key]["ci95_pp"]
            if center is None:
                continue
            error = [[center - bounds[0]], [bounds[1] - center]] if bounds else None
            axis.errorbar(center, i + (j - .5) * .22, xerr=error, fmt="o", capsize=5,
                          color=color, label=label if i == 0 else None)
    axis.axvline(0, color="#535d6c", linestyle="--", linewidth=1)
    axis.set(yticks=[0, 1], yticklabels=["По событиям", "Равный вес пользователей"], ylim=(-.5, 1.5),
             xlabel="Рекомендации минус самостоятельный выбор, п. п.",
             title="Первые наблюдаемые прослушивания · Listen+ и 95% интервалы")
    axis.grid(axis="x", alpha=.2)
    axis.legend(frameon=False, loc="lower right")
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("eda", "late"))
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the frozen revision")
    args.output.mkdir(parents=True, exist_ok=True)
    evidence = early_eda(args.input, args.output) if args.stage == "eda" else late_r2(args.input)
    if args.stage == "late":
        plot_r2(evidence, args.output / "late-comparison.png")
    evidence.update({"revision": REVISION, "file_sha256": FILE_SHA256, "cutoff": CUTOFF,
                     "cohort": "sha256(uid) % 100 == 0"})
    (args.output / f"{args.stage}.json").write_text(json.dumps(evidence, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
