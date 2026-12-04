"""Profile quality and distributions across all rows of the pinned Yambda 50M file."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from d0_parquet_audit import COLUMNS, EVENT_TYPES, FILE_SHA256, REVISION, file_digest

KINDS = sorted(EVENT_TYPES)
LISTEN = KINDS.index("listen")
MISSING = np.iinfo(np.uint32).max
VOCABULARY = pa.array(KINDS)


def encode_rows(batch):
    kinds = pc.index_in(pc.cast(batch.column("event_type"), pa.string()), value_set=VOCABULARY)
    return np.column_stack([
        pc.fill_null(pc.cast(kinds if name == "event_type" else batch.column(name), pa.uint32()), int(MISSING)).to_numpy()
        for name in COLUMNS
    ])


def last_bin_start(rows):
    uid, ts = rows[:, 0], rows[:, 2]
    if np.any((uid[1:] < uid[:-1]) | ((uid[1:] == uid[:-1]) & (ts[1:] < ts[:-1]))):
        raise ValueError("Duplicate scan expects rows ordered by uid and timestamp")
    different = np.flatnonzero((uid != uid[-1]) | (ts != ts[-1]))
    return int(different[-1]) + 1 if different.size else 0


def repeated_bin_rows(rows):
    neighbors = (rows[1:, 0] == rows[:-1, 0]) & (rows[1:, 2] == rows[:-1, 2])
    return np.r_[False, neighbors] | np.r_[neighbors, False]


def tally(counter, data):
    values, counts = np.unique(data, return_counts=True)
    counter.update(dict(zip(map(int, values), map(int, counts), strict=True)))


def count_duplicates(rows, duplicates):
    if len(rows) < 2:
        return
    distinct, counts = np.unique(rows[repeated_bin_rows(rows)], axis=0, return_counts=True)
    for kind, name in enumerate(KINDS):
        duplicates[name] += int((counts[distinct[:, 3] == kind] - 1).sum())


def distribution(hist):
    values = np.array(sorted(hist))
    counts = np.array([hist[value] for value in values])
    positions = np.cumsum(counts)
    # Quantiles use the nearest rank in the complete (unexpanded) histogram.
    quantiles = np.searchsorted(positions, np.ceil(positions[-1] * np.array([.01, .05, .25, .5, .75, .95, .99])))
    return {"n": int(positions[-1]), "min": int(values[0]), "max": int(values[-1]),
            **dict(zip(("p01", "p05", "p25", "median", "p75", "p95", "p99"),
                       map(int, values[quantiles]), strict=True))}


def profile(path):
    parquet = pq.ParquetFile(path)
    item_col = parquet.schema.names.index("item_id")
    highest_item = max(parquet.metadata.row_group(i).column(item_col).statistics.max
                       for i in range(parquet.num_row_groups))
    shortest = np.full(highest_item + 1, MISSING, dtype=np.uint32)
    longest = np.zeros(highest_item + 1, dtype=np.uint32)
    events, duplicates, totals = defaultdict(Counter), Counter(), Counter()
    playback, length = defaultdict(Counter), defaultdict(Counter)
    carry = np.empty((0, len(COLUMNS)), dtype=np.uint32)
    for batch in parquet.iter_batches(columns=COLUMNS, batch_size=262_144):
        rows = encode_rows(batch)
        if (rows[:, 3] == MISSING).any():
            raise ValueError("Unknown event type in the pinned file")
        uid, item, ts, kind, source, ratio, duration = rows.T
        for label, field in (("uid", uid), ("item", item), ("timestamp", ts), ("source", source)):
            totals[f"missing_{label}"] += int(np.count_nonzero(field == MISSING))
        totals["invalid_non_null_source"] += int(np.count_nonzero((source > 1) & (source != MISSING)))
        for index, name in enumerate(KINDS):
            mask = kind == index
            tally(events[name], source[mask])
            totals[f"{name}_missing_ratio"] += int(np.count_nonzero(mask & (ratio == MISSING)))
            totals[f"{name}_missing_duration"] += int(np.count_nonzero(mask & (duration == MISSING)))
        listen = kind == LISTEN
        for flag in (0, 1):
            mask = listen & (source == flag)
            tally(playback[flag], ratio[mask & (ratio != MISSING)])
            tally(length[flag], duration[mask & (duration != MISSING)])
        valid_length = listen & (item != MISSING) & (duration != MISSING) & (duration != 0)
        np.minimum.at(shortest, item[valid_length], duration[valid_length])
        np.maximum.at(longest, item[valid_length], duration[valid_length])

        # The file is sorted by uid and bin. Keep the last group for cross-batch duplicates.
        rows = np.concatenate((carry, rows))
        boundary = last_bin_start(rows)
        count_duplicates(rows[:boundary], duplicates)
        carry = rows[boundary:].copy()

    count_duplicates(carry, duplicates)
    observed = longest > 0
    differences = longest[observed] - shortest[observed]
    return {
        "revision": REVISION, "file_sha256": FILE_SHA256, "rows": parquet.metadata.num_rows,
        "events_by_type_and_source": events, "nulls_and_invalid_values": totals,
        "duplicate_extra_rows_by_type": duplicates,
        "tracks_with_known_positive_length": int(observed.sum()),
        "tracks_with_multiple_lengths": int(np.count_nonzero(differences)),
        "tracks_with_length_range_over_5s": int(np.count_nonzero(differences > 5)),
        "tracks_with_length_range_over_30s": int(np.count_nonzero(differences > 30)),
        "sources": {
            name: {
                "playback": distribution(playback[flag]), "length_seconds": distribution(length[flag]),
                "pct_eq_0": playback[flag][0],
                "pct_le_5": sum(n for v, n in playback[flag].items() if v <= 5),
                "pct_eq_100": playback[flag][100],
                "pct_gt_100": sum(n for v, n in playback[flag].items() if v > 100),
                "pct_gt_200": sum(n for v, n in playback[flag].items() if v > 200),
                "length_eq_0": length[flag][0],
                "length_lt_30_positive": sum(n for v, n in length[flag].items() if 0 < v < 30),
                "length_gt_600": sum(n for v, n in length[flag].items() if v > 600),
            } for flag, name in enumerate(("recommendation", "organic"))
        },
    }


def plot(result, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, (events, tails) = plt.subplots(1, 2, figsize=(12, 5.2), layout="constrained")
    figure.suptitle("Yambda 50M · все 47,79 млн строк", fontsize=16)
    event_names = ("listen", "like", "unlike", "dislike", "undislike")
    event_counts = [sum(result["events_by_type_and_source"][name].values()) for name in event_names]
    bars = events.barh(event_names[::-1], event_counts[::-1], color="#4465a9")
    events.bar_label(bars, labels=[f"{n:,}".replace(",", " ") for n in event_counts[::-1]], padding=4)
    events.set(xscale="log", xlim=(10_000, 350_000_000), xlabel="Число строк · логарифмическая шкала",
               title="Прослушивания и реакции")
    keys = ("pct_eq_0", "pct_eq_100", "pct_gt_100", "length_lt_30_positive", "length_gt_600")
    positions = np.arange(len(keys))
    for i, (source, summary) in enumerate(result["sources"].items()):
        counts = [100 * summary[key] / summary["playback"]["n"] for key in keys]
        rec = source == "recommendation"
        tails.scatter(counts, positions + (i - .5) * .2, color="#355bc0" if rec else "#bd5f30",
                      label="Рекомендации" if rec else "Самостоятельный выбор")
    tails.set(xscale="log", xlabel="Доля прослушиваний источника, % · логарифмическая шкала",
              yticks=positions, yticklabels=["Прослушано 0%", "Прослушано 100%", "Прослушано >100%",
                                            "Трек короче 30 с", "Трек длиннее 10 мин"],
              title="Крайние значения по источникам")
    tails.invert_yaxis()
    tails.legend(frameon=False, loc="upper left")
    for axis in (events, tails):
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
    result = profile(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.chart:
        plot(result, args.chart)


if __name__ == "__main__":
    main()
