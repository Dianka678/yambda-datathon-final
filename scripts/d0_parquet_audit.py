"""Audit the early window of the Yambda flat 50M Parquet file."""

import argparse
import csv
import hashlib
import json
import math
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import time
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path


SOURCE_PATH = "flat/50m/multi_event.parquet"
REVISION = "eb2b2586d41846153dfb8d0fd7f63e9509fb5b21"
FILE_SHA256 = "b92f6c97277a554c8a7d6cfea900eca51639fd53a3e6c4fa58b82e35fd35804d"
COLUMNS = (
    "uid", "item_id", "timestamp", "event_type", "is_organic",
    "played_ratio_pct", "track_length_seconds",
)
SOURCES = ("recommendation", "organic")
EVENT_SOURCES = (*SOURCES, "unknown")
PAIR_SOURCES = (*EVENT_SOURCES, "source_conflict", "undated_only")
EVENT_TYPES = {"listen", "like", "dislike", "unlike", "undislike"}
EVENT_COUNTS = (
    "listen_rows", "ratio_known_rows", "ratio_missing_rows", "ratio_invalid_rows",
    "ratio_negative_rows", "ratio_nonfinite_rows", "ratio_above_100_rows",
    "length_zero_rows", "length_missing_rows", "length_invalid_rows", "length_negative_rows",
    "length_nonfinite_rows", "source_missing_rows", "source_invalid_rows",
    "duplicate_extra_rows", "invalid_item_rows",
)
PAIR_COUNTS = (
    "first_pairs", "undated_only_pairs", "tied_first_pairs", "excluded_pairs", "N", "L",
)
LENGTH_SEGMENTS = ("lt120", "120_to_lt240", "ge240", "zero_or_unknown")
LENGTH_QUALITY_COUNTS = (
    "listen_rows", "ratio_missing_rows", "length_missing_rows", "length_zero_rows", "length_invalid_rows",
)
NAN_KEY = object()


def valid_id(value):
    return value is not None and value >= 0


def valid_number(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def length_segment(seconds):
    if not valid_number(seconds) or seconds == 0:
        return "zero_or_unknown"
    if seconds < 120:
        return "lt120"
    if seconds < 240:
        return "120_to_lt240"
    return "ge240"


def source_name(flag):
    return {0: "recommendation", 1: "organic"}.get(flag, "unknown")


def fraction(numerator, denominator):
    return numerator / denominator if denominator else None


@lru_cache(maxsize=65_536)
def uid_bucket(uid):
    digest = hashlib.sha256(str(uid).encode("ascii")).digest()
    return int.from_bytes(digest, "big") % 100


def normalized_value(value):
    return NAN_KEY if isinstance(value, float) and math.isnan(value) else value


@dataclass(slots=True)
class FirstListen:
    timestamp: int
    row: tuple
    count: int = 1
    differing_rows: bool = False
    source_conflict: bool = False
    ratio_conflict: bool = False
    other_conflict: bool = False

    def add_tie(self, row):
        self.count += 1
        self.differing_rows |= row != self.row
        self.source_conflict |= row[4] != self.row[4]
        self.ratio_conflict |= row[5] != self.row[5]
        self.other_conflict |= row[6:] != self.row[6:]


@dataclass
class Coverage:
    by_source: dict = field(default_factory=lambda: {source: {} for source in SOURCES})

    def add(self, source, uid, is_plus):
        users = self.by_source[source]
        n, l = users.get(uid, (0, 0))
        users[uid] = (n + 1, l + is_plus)

    def results(self):
        rec, org = (self.by_source[source] for source in SOURCES)
        both = rec.keys() & org.keys()
        return {
            "paired_users": len(both),
            "union_users": len(rec) + len(org) - len(both),
            "paired_mean_diff_pp": (
                100 * math.fsum(rec[u][1] / rec[u][0] - org[u][1] / org[u][0] for u in both)
                / len(both) if both else None
            ),
        }


class Audit:
    """State for selected rows only. Input rows follow COLUMNS, then any extra fields."""

    def __init__(self):
        self.events = {source: Counter() for source in EVENT_SOURCES}
        self.length_quality = defaultdict(Counter)
        self.event_levels = Counter()
        self.source_levels = Counter()
        self.early_invalid_item_rows = 0
        self.early_users = set()
        self.early_by_time = Counter()
        self.listens_by_source_time = {source: Counter() for source in EVENT_SOURCES}
        self.undated_rows = Counter()
        self.undated_pairs = set()
        self.first = {}
        self.seen = set()

    def add(self, row):
        uid, item, timestamp, event_type, flag, ratio, length, *_ = row
        if not valid_id(timestamp):
            self.undated_rows["missing" if timestamp is None else "negative"] += 1
            if event_type == "listen":
                self.undated_rows["listen"] += 1
                if valid_id(item):
                    self.undated_pairs.add((uid, item))
                else:
                    self.undated_rows["listen_invalid_item"] += 1
            return

        self.early_users.add(uid)
        self.early_by_time[timestamp] += 1
        self.event_levels[event_type] += 1
        self.source_levels[flag] += 1
        self.early_invalid_item_rows += not valid_id(item)
        if event_type != "listen":
            return

        source = source_name(flag)
        known_ratio = valid_number(ratio)
        self.listens_by_source_time[source][timestamp] += 1
        counts = self.events[source]
        counts["listen_rows"] += 1
        counts["ratio_known_rows"] += known_ratio
        counts["ratio_missing_rows"] += ratio is None
        counts["ratio_invalid_rows"] += ratio is not None and not known_ratio
        counts["ratio_negative_rows"] += ratio is not None and math.isfinite(ratio) and ratio < 0
        counts["ratio_nonfinite_rows"] += ratio is not None and not math.isfinite(ratio)
        counts["ratio_above_100_rows"] += known_ratio and ratio > 100
        counts["length_zero_rows"] += length == 0
        counts["length_missing_rows"] += length is None
        counts["length_invalid_rows"] += length is not None and not valid_number(length)
        counts["length_negative_rows"] += length is not None and math.isfinite(length) and length < 0
        counts["length_nonfinite_rows"] += length is not None and not math.isfinite(length)
        counts["source_missing_rows"] += flag is None
        counts["source_invalid_rows"] += flag is not None and source == "unknown"
        counts["invalid_item_rows"] += not valid_id(item)
        segment = self.length_quality[source, length_segment(length)]
        segment["listen_rows"] += 1
        segment["ratio_missing_rows"] += ratio is None
        segment["length_missing_rows"] += length is None
        segment["length_zero_rows"] += length == 0
        segment["length_invalid_rows"] += length is not None and not valid_number(length)
        row_key = tuple(map(normalized_value, row))
        if row_key in self.seen:
            counts["duplicate_extra_rows"] += 1
        else:
            self.seen.add(row_key)
        if not valid_id(item):
            return
        pair = (uid, item)
        first = self.first.get(pair)
        if first is None or timestamp < first.timestamp:
            self.first[pair] = FirstListen(timestamp, row_key)
        elif timestamp == first.timestamp:
            first.add_tie(row_key)

    def results(self, start, cutoff, window_cuts):
        windows = list(zip((start, *window_cuts), (*window_cuts, cutoff)))
        window_counts = [defaultdict(Counter) for _ in windows]
        window_coverage = [Coverage() for _ in windows]
        by_source = {source: Counter() for source in PAIR_SOURCES}
        pair_flags = {source: Counter() for source in PAIR_SOURCES}
        coverage = Coverage()
        length_pairs = defaultdict(Counter)
        length_users = defaultdict(set)
        for timestamp, count in self.early_by_time.items():
            counts = window_counts[bisect_right(window_cuts, timestamp)]
            counts["all"]["event_rows"] += count
        for source, times in self.listens_by_source_time.items():
            for timestamp, count in times.items():
                window_counts[bisect_right(window_cuts, timestamp)][source]["listen_rows"] += count

        undated_only = len(self.undated_pairs - self.first.keys())
        by_source["undated_only"].update(
            undated_only_pairs=undated_only, excluded_pairs=undated_only,
        )
        for pair, first in self.first.items():
            uid, _ = pair
            flag, ratio = first.row[4:6]
            source = "source_conflict" if first.source_conflict else source_name(flag)
            tied = first.count > 1
            window_number = bisect_right(window_cuts, first.timestamp)
            counts = by_source[source]
            window = window_counts[window_number][source]
            flags = pair_flags[source]
            counts["first_pairs"] += 1
            window["first_pairs"] += 1
            counts["tied_first_pairs"] += tied
            window["tied_first_pairs"] += tied
            flags["exact_only_tie"] += tied and not first.differing_rows
            flags["nonidentical_tie"] += first.differing_rows
            flags["source_conflict"] += first.source_conflict
            flags["ratio_conflict"] += first.ratio_conflict
            flags["other_conflict"] += first.other_conflict
            undated = pair in self.undated_pairs
            flags["undated_history"] += undated
            if not tied:
                flags["first_unknown_source"] += source == "unknown"
                flags["first_missing_ratio"] += ratio is None
                flags["first_invalid_ratio"] += ratio is not None and not valid_number(ratio)
            if tied or undated or source not in SOURCES or not valid_number(ratio):
                counts["excluded_pairs"] += 1
                window["excluded_pairs"] += 1
                continue
            is_plus = ratio > 50
            counts["N"] += 1
            counts["L"] += is_plus
            window["N"] += 1
            window["L"] += is_plus
            coverage.add(source, uid, is_plus)
            window_coverage[window_number].add(source, uid, is_plus)
            segment_key = source, length_segment(first.row[6])
            length_pairs[segment_key]["N"] += 1
            length_pairs[segment_key]["L"] += is_plus
            length_users[segment_key].add(uid)

        total_events = sum(self.events.values(), Counter())
        total_pairs = sum(by_source.values(), Counter())
        summary = [
            summary_row(source, self.events.get(source, Counter()), by_source[source], coverage)
            for source in PAIR_SOURCES
        ]
        summary.append(summary_row("all", total_events, total_pairs, coverage))
        summary[-1]["event_diff_pp"] = event_diff(by_source)
        exclusions = []
        for source in EVENT_SOURCES:
            counts = self.events[source]
            for metric in EVENT_COUNTS[1:]:
                base = "ratio_known_rows" if metric == "ratio_above_100_rows" else "listen_rows"
                exclusions.append(audit_row("early_listen", source, metric, counts[metric], base, counts[base]))
        exclusions.append(audit_row(
            "early_listen", "all", "unknown_source", self.events["unknown"]["listen_rows"],
            "listen_rows", total_events["listen_rows"],
        ))
        for source in (*PAIR_SOURCES, "all"):
            counts = total_pairs if source == "all" else by_source[source]
            flags = sum(pair_flags.values(), Counter()) if source == "all" else pair_flags[source]
            for reason in (
                "exact_only_tie", "nonidentical_tie", "source_conflict", "ratio_conflict",
                "other_conflict", "undated_history", "first_unknown_source", "first_missing_ratio",
                "first_invalid_ratio",
            ):
                exclusions.append(audit_row(
                    "dated_first_pairs", source, reason, flags[reason], "first_pairs", counts["first_pairs"],
                ))
            population = counts["first_pairs"] + counts["undated_only_pairs"]
            exclusions.append(audit_row(
                "dated_first_pairs", source, "excluded_pairs",
                counts["excluded_pairs"] - counts["undated_only_pairs"], "first_pairs", counts["first_pairs"],
            ))
            for reason in ("undated_only_pairs", "excluded_pairs"):
                exclusions.append(audit_row(
                    "candidate_pairs", source, reason, counts[reason], "candidate_pairs", population,
                ))

        time_windows = []
        for (lo, hi), counts, users in zip(windows, window_counts, window_coverage):
            total = sum(counts.values(), Counter())
            diff = event_diff(counts)
            for source in (*EVENT_SOURCES, "source_conflict", "all"):
                c = total if source == "all" else counts[source]
                row = {"start_inclusive": lo, "end_exclusive": hi, "source": source}
                row.update({metric: c[metric] for metric in ("listen_rows", *PAIR_COUNTS)})
                row.update(coverage_row(source, c, users))
                row["event_rows"] = c["event_rows"] if source == "all" else None
                row["event_diff_pp"] = diff if source == "all" else None
                time_windows.append(row)
        check_totals(summary, time_windows, sum(self.early_by_time.values()))
        length_segments = self.length_results(length_pairs, length_users, by_source)
        return summary, exclusions, time_windows, length_segments

    def length_results(self, length_pairs, length_users, by_source):
        rows = []
        for source in EVENT_SOURCES:
            source_rows = []
            for segment in LENGTH_SEGMENTS:
                key = source, segment
                quality = self.length_quality[key]
                n, l = length_pairs[key]["N"], length_pairs[key]["L"]
                if not 0 <= l <= n <= quality["listen_rows"]:
                    raise RuntimeError(f"Invalid duration segment counts for {source}/{segment}")
                row = {"source": source, "length_segment": segment}
                row.update({name: quality[name] for name in LENGTH_QUALITY_COUNTS})
                row.update(
                    ratio_missing_over_listen_rows=fraction(quality["ratio_missing_rows"], quality["listen_rows"]),
                    length_missing_over_listen_rows=fraction(quality["length_missing_rows"], quality["listen_rows"]),
                    N=n, L=l, L_over_N=fraction(l, n), eligible_users=len(length_users[key]),
                )
                source_rows.append(row)
            totals = self.events[source] + by_source[source]
            for name in (*LENGTH_QUALITY_COUNTS, "N", "L"):
                if sum(row[name] for row in source_rows) != totals[name]:
                    raise RuntimeError(f"Duration counts do not reconcile for {source}/{name}")
            rows.extend(source_rows)
        return rows


def coverage_row(source, pairs, coverage):
    result = {
        "L_over_N": fraction(pairs["L"], pairs["N"]),
        "eligible_users": len(coverage.by_source[source]) if source in SOURCES else 0,
        "paired_users": None,
        "union_users": None,
        "paired_mean_diff_pp": None,
    }
    if source == "all":
        result.update(coverage.results())
        result["eligible_users"] = result["union_users"]
    return result


def summary_row(source, events, pairs, coverage):
    row = {"source": source}
    row.update({metric: events[metric] for metric in EVENT_COUNTS})
    row.update({metric: pairs[metric] for metric in PAIR_COUNTS})
    population = pairs["first_pairs"] + pairs["undated_only_pairs"]
    row["candidate_pairs"] = population
    row["excluded_over_candidates"] = fraction(pairs["excluded_pairs"], population)
    row.update(coverage_row(source, pairs, coverage))
    row["event_diff_pp"] = None
    return row


def event_diff(by_source):
    rec_share, org_share = (fraction(by_source[source]["L"], by_source[source]["N"]) for source in SOURCES)
    return 100 * (rec_share - org_share) if rec_share is not None and org_share is not None else None


def audit_row(scope, source, metric, numerator, base, denominator):
    unit = "pairs" if scope in ("dated_first_pairs", "candidate_pairs") else "rows"
    return dict(scope=scope, unit=unit, source=source, metric=metric, numerator=numerator,
                denominator_metric=base, denominator=denominator, share=fraction(numerator, denominator))


def check_totals(summary, windows, early_rows):
    for row in summary:
        if not (0 <= row["L"] <= row["N"] <= row["listen_rows"]):
            raise RuntimeError("Invalid counts for listen, N or L")
        if row["excluded_pairs"] + row["N"] != row["candidate_pairs"]:
            raise RuntimeError("Pair counts do not reconcile")
        if row["listen_rows"] != sum(row[k] for k in (
            "ratio_known_rows", "ratio_missing_rows", "ratio_invalid_rows",
        )):
            raise RuntimeError("Ratio counts do not reconcile")
    rec, org, *_, total = summary
    if total["paired_users"] > min(rec["eligible_users"], org["eligible_users"]):
        raise RuntimeError("Paired user count is inconsistent")
    if total["union_users"] != rec["eligible_users"] + org["eligible_users"] - total["paired_users"]:
        raise RuntimeError("User coverage does not reconcile")
    totals = [row for row in windows if row["source"] == "all"]
    for name in ("listen_rows", "first_pairs", "N", "L"):
        if sum(row[name] for row in totals) != total[name]:
            raise RuntimeError(f"Window counts do not reconcile for {name}")
    if sum(row["event_rows"] for row in totals) != early_rows:
        raise RuntimeError("Early event counts do not reconcile")


def parquet_schema(parquet, pa):
    schema = parquet.schema_arrow
    if len(set(schema.names)) != len(schema) or not set(COLUMNS).issubset(schema.names):
        raise ValueError("Missing or repeated Parquet column names; required: " + ", ".join(COLUMNS))
    columns = (*COLUMNS, *(name for name in schema.names if name not in COLUMNS))
    for name in columns:
        dtype = schema.field(name).type
        dictionary = pa.types.is_dictionary(dtype)
        if dictionary:
            dtype = dtype.value_type
        integer = pa.types.is_integer(dtype)
        number = integer or pa.types.is_floating(dtype)
        string = pa.types.is_string(dtype) or pa.types.is_large_string(dtype) or pa.types.is_string_view(dtype)
        boolean = pa.types.is_boolean(dtype)
        if name in ("uid", "item_id", "timestamp"):
            supported = integer and (not dictionary or name == "item_id")
        elif name == "is_organic":
            supported = integer or boolean
        elif name == "event_type":
            supported = string
        elif name in ("played_ratio_pct", "track_length_seconds"):
            supported = number
        else:
            supported = number or string or boolean or pa.types.is_binary(dtype)
        if not supported:
            raise ValueError(f"Unsupported type for {name}: {dtype}")
    return columns, [
        {
            "name": f.name, "arrow_type": str(f.type), "nullable": f.nullable,
            "parquet_physical_type": parquet.schema.column(i).physical_type,
            "parquet_logical_type": str(parquet.schema.column(i).logical_type),
        }
        for i, f in enumerate(schema)
    ]


def peak_rss_bytes():
    try:
        import resource
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def check_memory(max_mib):
    if max_mib is None:
        return
    peak = peak_rss_bytes()
    if peak is None:
        raise RuntimeError("RSS measurement is unavailable on this platform")
    if peak > max_mib * 1024**2:
        raise RuntimeError(f"Peak RSS exceeded {max_mib} MiB; no result was published")


def early_mask(timestamps, cutoff, pa, pc):
    # Use the native type, including unsigned types, without narrowing the CLI bound.
    bits = timestamps.type.bit_width
    if pa.types.is_signed_integer(timestamps.type):
        bits -= 1
    nonnegative = pc.greater_equal(timestamps, pa.scalar(0, timestamps.type))
    if cutoff >= 1 << bits:
        return nonnegative
    return pc.and_(nonnegative, pc.less(timestamps, pa.scalar(cutoff, timestamps.type)))


@dataclass
class TimeProfile:
    minimum: int | None = None
    maximum: int | None = None
    counts: Counter = field(default_factory=lambda: Counter(rows=0, missing_timestamp_rows=0,
                                                             negative_timestamp_rows=0))

    def add(self, timestamps, cutoff, pa, pc):
        valid = timestamps.filter(pc.greater_equal(timestamps, pa.scalar(0, timestamps.type)))
        if len(valid):
            extrema = pc.min_max(valid).as_py()
            low, high = extrema["min"], extrema["max"]
            self.minimum = low if self.minimum is None else min(self.minimum, low)
            self.maximum = high if self.maximum is None else max(self.maximum, high)
        self.counts["rows"] += len(timestamps)
        self.counts["missing_timestamp_rows"] += timestamps.null_count
        self.counts["negative_timestamp_rows"] += len(timestamps) - timestamps.null_count - len(valid)
        if cutoff is not None:
            early = pc.sum(early_mask(valid, cutoff, pa, pc)).as_py() or 0
            self.counts["early_rows"] += early
            self.counts["late_rows"] += len(valid) - early

    def results(self):
        return {"timestamp_min": self.minimum, "timestamp_max": self.maximum, **self.counts}


def scan(parquet, columns, args, pa, pc):
    profile = TimeProfile()
    if args.cutoff is not None:
        profile.counts.update(early_rows=0, late_rows=0)
    counts = Counter()
    all_users, sampled_users = set(), set()
    audit = None if args.inspect else Audit()
    for batch in parquet.iter_batches(
        batch_size=args.batch_size, columns=["timestamp"] if args.inspect else columns, use_threads=False,
    ):
        timestamps = batch.column(batch.schema.get_field_index("timestamp"))
        profile.add(timestamps, args.cutoff, pa, pc)
        if audit is not None:
            uid = batch.column(batch.schema.get_field_index("uid"))
            unique = pc.unique(uid).to_pylist()
            valid_users = [u for u in unique if valid_id(u)]
            all_users.update(valid_users)
            chosen = [u for u in valid_users if uid_bucket(u) < args.cohort]
            sampled_users.update(chosen)
            early = pc.fill_null(early_mask(timestamps, args.cutoff, pa, pc), False)
            counts["missing_uid_rows"] += uid.null_count
            negative_uid = pc.less(uid, pa.scalar(0, uid.type))
            counts["negative_uid_rows"] += pc.sum(negative_uid).as_py() or 0
            invalid_uid = pc.fill_null(negative_uid, True)
            counts["early_invalid_uid_rows"] += pc.sum(pc.and_(early, invalid_uid)).as_py() or 0
            if chosen:
                selected = pc.is_in(uid, value_set=pa.array(chosen, type=uid.type))
                counts["sampled_rows"] += pc.sum(selected).as_py() or 0
                undated = pc.fill_null(pc.less(timestamps, pa.scalar(0, timestamps.type)), True)
                relevant = batch.filter(pc.and_(selected, pc.or_(early, undated))).to_pydict()
                for row in zip(*(relevant[name] for name in columns)):
                    audit.add(row)
        check_memory(args.max_rss_mib)
    if profile.counts["rows"] != parquet.metadata.num_rows:
        raise RuntimeError("Scan row count does not match the Parquet footer")
    if audit is not None:
        counts["users"] = len(all_users)
        counts["sampled_users"] = len(sampled_users)
        counts["early_sampled_users"] = len(audit.early_users)
        counts["early_sampled_rows"] = sum(audit.early_by_time.values())
        counts["early_invalid_item_rows"] = audit.early_invalid_item_rows
        counts["sampled_missing_timestamp_rows"] = audit.undated_rows["missing"]
        counts["sampled_negative_timestamp_rows"] = audit.undated_rows["negative"]
        counts["sampled_undated_listen_rows"] = audit.undated_rows["listen"]
        counts["sampled_undated_listen_invalid_item_rows"] = audit.undated_rows["listen_invalid_item"]
        counts["late_sampled_rows"] = (
            counts["sampled_rows"] - counts["early_sampled_rows"] - audit.undated_rows["missing"]
            - audit.undated_rows["negative"]
        )
        counts["early_unknown_event_type_rows"] = sum(
            n for level, n in audit.event_levels.items() if level not in EVENT_TYPES
        )
        counts["early_missing_source_rows"] = audit.source_levels[None]
        counts["early_invalid_source_rows"] = sum(
            n for level, n in audit.source_levels.items() if level is not None and level not in (0, 1)
        )
    return profile, counts, audit


def window_limits(minimum, cutoff, explicit_cuts):
    start = min(minimum, cutoff) if minimum is not None else cutoff
    if explicit_cuts:
        if list(explicit_cuts) != sorted(set(explicit_cuts)) or not all(start < t < cutoff for t in explicit_cuts):
            raise ValueError("Window cuts must be increasing, unique and strictly inside [timestamp_min, cutoff)")
        return start, explicit_cuts
    span = cutoff - start
    return start, sorted({start + span * i // 3 for i in (1, 2)} - {start, cutoff})


def counts_by_level(counter):
    ordered_levels = sorted(counter, key=lambda value: (value is not None, str(value)))
    return [{"value": key, "rows": counter[key]} for key in ordered_levels]


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git_commit():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent,
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def export(output, manifest, tables):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".d0-") as temporary:
        staging = Path(temporary) / "run"
        staging.mkdir()
        for name, rows in tables.items():
            with (staging / name).open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
        manifest["csv_output_bytes"] = sum(file.stat().st_size for file in staging.iterdir())
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8",
        )
        staging.rename(output)


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--revision", required=True, help="Full Hugging Face commit SHA")
    parser.add_argument("--expected-sha256", help="Published file digest; required for other revisions")
    parser.add_argument("--inspect", action="store_true", help="Inspect schema and time volumes only")
    parser.add_argument("--cutoff", type=int, help="Exclusive early boundary in source time bins")
    parser.add_argument("--window-cut", type=int, action="append", default=[])
    parser.add_argument("--cohort", type=int, choices=(1, 5), default=1)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--max-rss-mib", type=int, help="Optional peak RSS threshold checked between batches")
    parser.add_argument("--output", type=Path, help="New directory for a completed audit")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[0-9a-f]{40}", args.revision):
        parser.error("--revision must be a full lowercase commit SHA")
    if args.revision == REVISION:
        if args.expected_sha256 is not None and args.expected_sha256 != FILE_SHA256:
            parser.error("--expected-sha256 conflicts with the published digest for the pinned revision")
        args.expected_sha256 = FILE_SHA256
    if not re.fullmatch(r"[0-9a-f]{64}", args.expected_sha256 or ""):
        parser.error("--expected-sha256 must be a full lowercase SHA-256 digest")
    if args.batch_size <= 0 or (args.max_rss_mib is not None and args.max_rss_mib <= 0):
        parser.error("--batch-size and --max-rss-mib must be positive")
    if args.cutoff is not None and args.cutoff < 0:
        parser.error("--cutoff must be nonnegative")
    if args.inspect:
        if args.output is not None or args.window_cut:
            parser.error("--inspect prints to stdout and accepts no --output or --window-cut")
    elif args.cutoff is None or args.output is None:
        parser.error("an audit requires the agreed --cutoff and a new --output directory")
    return args


def reproducible_command(args):
    command = [
        "python", "scripts/d0_parquet_audit.py", "--input", f"data/{SOURCE_PATH}",
        "--revision", args.revision, "--expected-sha256", args.expected_sha256,
    ]
    if args.inspect:
        command.append("--inspect")
    else:
        command.extend(["--cohort", str(args.cohort), "--output", f"data/d0-replay-{args.cohort}pct"])
    if args.cutoff is not None:
        command.extend(["--cutoff", str(args.cutoff)])
    for cut in args.window_cut:
        command.extend(["--window-cut", str(cut)])
    command.extend(["--batch-size", str(args.batch_size)])
    if args.max_rss_mib is not None:
        command.extend(["--max-rss-mib", str(args.max_rss_mib)])
    return shlex.join(command)


def run(args):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    started = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat()
    if args.output is not None and (args.output.exists() or args.output.is_symlink()):
        raise FileExistsError(f"Output directory already exists: {args.output}")
    initial_stat = args.input.stat()
    digest = file_digest(args.input)
    if digest != args.expected_sha256:
        raise ValueError("Input SHA-256 does not match the expected file digest")
    parquet = pq.ParquetFile(args.input, page_checksum_verification=True, pre_buffer=False)
    try:
        columns, schema = parquet_schema(parquet, pa)
        profile, counts, audit = scan(parquet, columns, args, pa, pc)
        row_groups = parquet.metadata.num_row_groups
    finally:
        parquet.close()
    final_stat = args.input.stat()
    if (initial_stat.st_size, initial_stat.st_mtime_ns, initial_stat.st_ino) != (
        final_stat.st_size, final_stat.st_mtime_ns, final_stat.st_ino,
    ):
        raise RuntimeError("Input changed during the run")
    manifest = {
        "status": "inspection_completed" if args.inspect else "audit_completed",
        "data_revision": args.revision,
        "source_path": SOURCE_PATH,
        "source_hash": {"algorithm": "sha256", "value": digest, "verified_against_expected": True},
        "source_bytes": initial_stat.st_size,
        "schema": schema,
        "row_groups": row_groups,
        "timestamp_unit": "5-second source bins per the Yambda dataset card",
        "timestamp_unit_reference": f"https://huggingface.co/datasets/yandex/yambda/blob/{args.revision}/README.md",
        "file_profile": profile.results(),
        "cutoff_exclusive": args.cutoff,
        "batch_size": args.batch_size,
        "rss_threshold_mib": args.max_rss_mib,
        "git_commit": git_commit(),
        "script_sha256": file_digest(Path(__file__)),
        "python": platform.python_version(),
        "pyarrow": pa.__version__,
        "command": reproducible_command(args),
        "started_at_utc": started_at,
    }
    if audit is not None:
        start, window_cuts = window_limits(profile.minimum, args.cutoff, args.window_cut)
        summary, exclusions, windows, length_segments = audit.results(start, args.cutoff, window_cuts)
        for metric, n in (
            ("early_invalid_uid_rows", counts["early_invalid_uid_rows"]),
            ("early_invalid_item_rows", counts["early_invalid_item_rows"]),
            ("early_unknown_event_type_rows", counts["early_unknown_event_type_rows"]),
            ("early_missing_source_rows", counts["early_missing_source_rows"]),
            ("early_invalid_source_rows", counts["early_invalid_source_rows"]),
        ):
            all_rows = metric == "early_invalid_uid_rows"
            scope = "file_early_rows" if all_rows else "sampled_early_rows"
            denominator = profile.counts["early_rows"] if all_rows else counts["early_sampled_rows"]
            exclusions.append(audit_row(scope, "all", metric, n, scope, denominator))
        exclusions.append(audit_row(
            "sampled_undated_listens", "all", "invalid_item_rows",
            counts["sampled_undated_listen_invalid_item_rows"], "sampled_undated_listen_rows",
            counts["sampled_undated_listen_rows"],
        ))
        manifest.update(
            sample_rule='int(SHA256(str(uid).encode("ascii")).hexdigest(), 16) % 100 '
                        + ("== 0" if args.cohort == 1 else "< 5"),
            cohort_percent=args.cohort,
            cohort_counts=dict(counts),
            history_and_early_window={"start_inclusive": start, "end_exclusive": args.cutoff},
            late_window={"start_inclusive": args.cutoff, "outcomes_examined": False},
            window_cuts=window_cuts,
            length_segments_seconds={
                "lt120": "0 < length < 120", "120_to_lt240": "120 <= length < 240",
                "ge240": "240 <= length", "zero_or_unknown": "zero, missing, negative or non-finite length",
            },
            early_event_type_levels=counts_by_level(audit.event_levels),
            early_is_organic_levels=counts_by_level(audit.source_levels),
            tie_policy="exclude all ties at minimum timestamp, including identical rows",
            duplicate_policy="count extra copies across batches by all original columns; "
                             "nulls equal nulls, NaNs equal NaNs, signed zeroes equal; do not remove rows",
            duplicate_columns=list(columns),
            eligibility_policy="minimum dated listen before cutoff, valid uid and item_id, flag 0 or 1, "
                               "finite nonnegative ratio; ties and undated listen history excluded; "
                               "length audited separately; Listen+ is strictly greater than 50",
            memory_strategy="one batch plus exact cohort state in memory; no disk spill",
        )
    check_memory(args.max_rss_mib)
    manifest.update(peak_rss_bytes=peak_rss_bytes(), elapsed_seconds=time.monotonic() - started)
    if args.inspect:
        print(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False))
    else:
        export(args.output, manifest, {
            "summary.csv": summary, "exclusions.csv": exclusions, "time_windows.csv": windows,
            "length_segments.csv": length_segments,
        })
        print(args.output / "manifest.json")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = parse_args(argv)
    try:
        run(args)
    except ModuleNotFoundError as error:
        if error.name != "pyarrow":
            raise
        print("Install PyArrow using: python -m pip install -r requirements-d0.txt", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, OSError, MemoryError) as error:
        print(f"D0 failed: {error or type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
