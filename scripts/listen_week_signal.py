"""Compare source changes by week and next choices after a recommended start."""

import argparse
from collections import Counter, defaultdict
from itertools import groupby
import json
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, file_digest, valid_id, valid_number
from listen_dislike_diagnostics import BUCKETS
from listen_next_start import DAY, WEEK
from listen_research import selected_rows


def weekly_association(path):
    release = json.loads(path.read_text(encoding="utf-8").split("=", 1)[1].strip().removesuffix(";"))
    weeks = defaultdict(dict)
    for row in release["rows"]:
        if row["period_key"] == "overall" and row["length_segment"] == "all" and not row["is_partial_week"]:
            weeks[row["week_index"]][row["source"]] = row
    rates = {}
    for week, sources in weeks.items():
        if not {"organic", "recommendation"} <= sources.keys():
            continue
        organic = sources["organic"]["n_events"]
        recommendation = sources["recommendation"]
        rates[week] = np.array((organic / (organic + recommendation["n_events"]),
                               recommendation["n_listen_plus"] / recommendation["n_events"]))
    changes = {week: rates[week] - rates[week - 1] for week in sorted(rates) if week - 1 in rates}
    values = np.array(list(changes.values()))
    return {
        "analysis_run_id": release["analysis_run_id"], "comparisons": len(changes),
        "pearson_r": float(np.corrcoef(values.T)[0, 1]),
        "flags": int(((values[:, 0] > 0) & (values[:, 1] < 0)).sum()),
        "changes": [{"week": week + 1, "organic_share_pp": float(value[0] * 100),
                     "recommendation_depth_pp": float(value[1] * 100)} for week, value in changes.items()],
    }


def next_choices(history, first, last):
    groups = {"short": Counter(), "deep": Counter()}
    seen = set()
    anchor = None
    listens = (row for row in history if row[3] == "listen" and row[2] is not None and valid_id(row[1]))
    for timestamp, batch in groupby(listens, key=lambda row: row[2]):
        events = list(batch)
        if anchor is not None:
            time, depth = anchor
            next_group = "none"
            if timestamp - time <= DAY:
                starts = {(row[1], row[4]) for row in events}
                next_group = {0: "recommendation", 1: "organic"}.get(next(iter(starts))[1], "ambiguous") if len(starts) == 1 else "ambiguous"
            groups[depth][next_group] += 1
            anchor = None
        if timestamp >= last:
            break
        _, item, _, _, source, ratio, _ = events[0]
        if first <= timestamp and len(events) == 1 and item not in seen and source == 0 and valid_number(ratio) and ratio >= 0:
            anchor = timestamp, "deep" if ratio > 50 else "short"
        seen.update(row[1] for row in events)
    if anchor is not None:
        groups[anchor[1]]["none"] += 1
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "weeks", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        raise ValueError("Expected the pinned Yambda event file")
    print("Counting next starts during week 37", flush=True)
    comparison = weekly_association(args.weeks)
    deltas = []
    total = {"short": Counter(), "deep": Counter()}
    for _, history in groupby(selected_rows(args.input, early_only=False, buckets=BUCKETS), key=lambda row: row[0]):
        groups = next_choices(history, 36 * WEEK, 37 * WEEK)
        for key, counts in groups.items():
            total[key].update(counts)
        short, deep = groups["short"], groups["deep"]
        if short and deep:
            deltas.append(100 * (short["organic"] / short.total() - deep["organic"] / deep.total()))
    values = np.asarray(deltas)
    rng = np.random.default_rng(20261204)
    bootstrap = [float(rng.choice(values, len(values), replace=True).mean()) for _ in range(2000)]
    result = {"event_sha256": FILE_SHA256, "buckets": list(BUCKETS), "weekly": comparison,
              "week_37_next_after_recommendation": total, "paired_users": len(values),
              "paired_organic_short_minus_deep_pp": float(values.mean()),
              "paired_organic_ci95": np.quantile(bootstrap, [.025, .975]).tolist()}
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
