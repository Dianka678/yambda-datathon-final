import csv
import hashlib
import io
import json
import random
import shlex
import tempfile
import unittest
from collections import defaultdict
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import d0_parquet_audit as d0

try:
    import pyarrow as pa
    import pyarrow.parquet as pq
except ModuleNotFoundError as error:
    if error.name != "pyarrow":
        raise
    pa = pq = None


def selected(uid, cohort=1):
    return int(hashlib.sha256(str(uid).encode("ascii")).hexdigest(), 16) % 100 < cohort


U1, U2, U3 = [uid for uid in range(1000) if selected(uid)][:3]
U5 = next(uid for uid in range(1000) if selected(uid, 5) and not selected(uid))
OUTSIDE = next(uid for uid in range(1000) if not selected(uid, 5))
CUTOFF = 20
COLUMNS = (*d0.COLUMNS, "extra")


def event(uid, item, ts, source=0, ratio=80, length=180, kind="listen", extra="a"):
    return uid, item, ts, kind, source, ratio, length, extra


def fixture():
    return [
        event(U1, 1, 5, ratio=None), event(U1, 1, 10),  # Earlier missing ratio
        event(U1, 2, 5, source=2), event(U1, 2, 9),      # Earlier unknown source
        event(U1, 3, 1, kind="like", ratio=None), event(U1, 3, 6, ratio=50, length=0),
        event(U1, 4, 13, source=1, ratio=110, length=None),
        event(U1, 5, 7), event(U1, 5, 7, source=1, ratio=30),
        event(U1, 6, 8, ratio=None, length=None), event(U1, 6, 8, ratio=None, length=None),
        event(U1, 7, 12), event(U1, 7, 12, source=1), event(U1, 7, 4, ratio=30),
        event(U1, 8, 11), event(U1, 8, None),
        event(U1, 9, None), event(U1, 9, CUTOFF),
        event(U1, 10, CUTOFF), event(U1, None, 13),
        event(U1, 11, 15, kind="other"), event(U1, 11, 16, kind=None),
        event(U1, 12, 17, source=None),
        event(U1, 13, 18, ratio=-1), event(U1, 13, 19, ratio=70),
        event(U1, 14, 18, ratio=float("nan"), length=float("inf")),
        event(U1, 15, 19, extra="a"), event(U1, 15, 19, extra="b"),
        event(U1, 16, 19, ratio=55), event(U1, 16, 19, ratio=60),
        event(U2, 3, 2, source=1, ratio=45), event(U2, 3, 15, source=0),
        event(U2, 4, 3, source=0), event(U2, 5, 19, source=1, ratio=90),
        event(U3, 3, 2, source=1, ratio=51), event(U3, 4, -1),
        event(U5, 1, 5, source=1), event(OUTSIDE, 1, 5),
        event(None, 3, 2, source=1, ratio=90), event(-1, 3, 2),
    ]


def reference(rows, cohort=1, cutoff=CUTOFF):
    """Group whole fixture first, then inspect each list's true minimum."""
    groups = defaultdict(list)
    unknown_times = set()
    for uid, item, ts, kind, source, ratio, *_ in rows:
        if uid is None or uid < 0 or not selected(uid, cohort) or item is None or item < 0 or kind != "listen":
            continue
        if ts is None or ts < 0:
            unknown_times.add((uid, item))
        elif ts < cutoff:
            groups[uid, item].append((ts, source, ratio))
    qualified = {0: [], 1: []}
    for pair, events in groups.items():
        earliest = min(ts for ts, *_ in events)
        at_min = [(flag, ratio) for ts, flag, ratio in events if ts == earliest]
        if pair in unknown_times or len(at_min) != 1:
            continue
        [(flag, ratio)] = at_min
        if flag in qualified and ratio is not None and float("inf") > ratio >= 0:
            qualified[flag].append((pair[0], earliest, ratio > 50))
    return qualified, len(set(groups) | unknown_times)


def summarize(rows, cutoff=CUTOFF):
    audit = d0.Audit()
    for row in rows:
        uid, _, ts, *_ = row
        if uid is not None and uid >= 0 and selected(uid) and (ts is None or ts < cutoff):
            audit.add(row)
    start, cuts = d0.window_limits(1, cutoff, [])
    return audit.results(start, cutoff, cuts)


def rows_by_source(rows):
    return {row["source"]: row for row in rows}


class AuditTests(unittest.TestCase):
    def test_sampling_matches_full_sha256_and_nested_cohorts(self):
        small = {u for u in range(10_000) if d0.uid_bucket(u) == 0}
        large = {u for u in range(10_000) if d0.uid_bucket(u) < 5}
        self.assertTrue(small < large)
        self.assertEqual(small, {u for u in range(10_000) if selected(u)})
        self.assertEqual(large, {u for u in range(10_000) if selected(u, 5)})

    def test_exact_reference_and_interval_invariants(self):
        rows = fixture()
        aggregate, _, windows, _ = summarize(rows)
        summary = rows_by_source(aggregate)
        qualified, candidates = reference(rows)
        for flag, source in enumerate(("recommendation", "organic")):
            events = qualified[flag]
            self.assertEqual(summary[source]["N"], len(events))
            self.assertEqual(summary[source]["L"], sum(plus for _, _, plus in events))
            self.assertEqual(summary[source]["eligible_users"], len({u for u, _, _ in events}))
            for window in (w for w in windows if w["source"] == source):
                eligible = [e for e in events if window["start_inclusive"] <= e[1] < window["end_exclusive"]]
                self.assertEqual(window["N"], len(eligible))
                self.assertEqual(window["L"], sum(e[2] for e in eligible))
                self.assertEqual(window["eligible_users"], len({e[0] for e in eligible}))
        total = summary["all"]
        self.assertEqual(total["candidate_pairs"], candidates)
        self.assertEqual(total["excluded_pairs"], candidates - total["N"])
        self.assertEqual(total["paired_users"], 2)
        self.assertEqual(total["union_users"], 3)
        self.assertAlmostEqual(total["paired_mean_diff_pp"], -25)
        self.assertGreater(sum(w["union_users"] for w in windows if w["source"] == "all"), total["union_users"])

    def test_quality_and_tie_counts(self):
        aggregate, exclusions, _, _ = summarize(fixture())
        summary = rows_by_source(aggregate)
        rec = summary["recommendation"]
        self.assertEqual(rec["ratio_missing_rows"], 3)
        self.assertEqual(rec["ratio_invalid_rows"], 2)
        self.assertEqual(rec["ratio_negative_rows"], 1)
        self.assertEqual(rec["ratio_nonfinite_rows"], 1)
        self.assertEqual(rec["length_zero_rows"], 1)
        self.assertEqual(rec["duplicate_extra_rows"], 1)
        self.assertEqual(rec["invalid_item_rows"], 1)
        self.assertEqual(summary["organic"]["ratio_above_100_rows"], 1)
        self.assertEqual(summary["organic"]["length_missing_rows"], 1)
        totals = {r["metric"]: r for r in exclusions if r["source"] == "all"}
        expected = {"exact_only_tie": 1, "nonidentical_tie": 3, "source_conflict": 1,
                    "ratio_conflict": 2, "other_conflict": 1, "undated_history": 1,
                    "undated_only_pairs": 2, "first_missing_ratio": 1, "first_invalid_ratio": 2}
        self.assertEqual({name: totals[name]["numerator"] for name in expected}, expected)
        self.assertEqual(totals["excluded_pairs"]["denominator"], summary["all"]["candidate_pairs"])
        self.assertEqual(summary["source_conflict"]["first_pairs"], 1)
        self.assertEqual(summary["source_conflict"]["N"], 0)

    def test_order_and_late_changes_leave_early_results_identical(self):
        rows = fixture()
        expected = summarize(rows)
        random.Random(41).shuffle(rows)
        rows.extend([event(U1, 2, CUTOFF, ratio=3), event(U2, 4, CUTOFF + 8, ratio=300)])
        self.assertEqual(summarize(rows), expected)

    def test_empty_and_single_source(self):
        summary, _, _, _ = summarize([])
        self.assertEqual(rows_by_source(summary)["all"]["N"], 0)
        self.assertIsNone(rows_by_source(summary)["all"]["L_over_N"])
        summary, _, _, _ = summarize([event(U1, 1, 1, ratio=50)])
        summary = rows_by_source(summary)
        self.assertEqual(summary["recommendation"]["L_over_N"], 0)
        self.assertIsNone(summary["organic"]["L_over_N"])
        self.assertIsNone(summary["all"]["event_diff_pp"])

    def test_duplicate_floats_and_extra_columns(self):
        nan = float("nan")
        rows = [event(U1, 1, 3, ratio=nan), event(U1, 1, 3, ratio=float("nan")),
                event(U1, 2, 4, length=-0.0), event(U1, 2, 4, length=0.0)]
        summary, _, _, _ = summarize(rows)
        self.assertEqual(rows_by_source(summary)["all"]["duplicate_extra_rows"], 2)
        self.assertEqual(rows_by_source(summary)["all"]["tied_first_pairs"], 2)

    def test_window_limits_validate_boundaries(self):
        self.assertEqual(d0.window_limits(2, 10, []), (2, [4, 7]))
        self.assertEqual(d0.window_limits(2, 10, [3, 8]), (2, [3, 8]))
        self.assertEqual(d0.window_limits(9, 10, []), (9, []))
        for cuts in ([2], [10], [4, 4], [7, 5]):
            with self.assertRaises(ValueError):
                d0.window_limits(2, 10, cuts)

    def test_duration_bins_reconcile_and_use_length_of_first_listen(self):
        rows = [
            event(U1, 1, 2, length=119), event(U1, 1, 3, length=240),
            event(U1, 2, 2, length=120, ratio=None), event(U1, 2, 3, length=120),
            event(U1, 3, 2, length=239, ratio=50),
            event(U1, 4, 2, length=240), event(U1, 5, 2, length=0),
            event(U2, 6, 2, length=None), event(U2, 7, 2, length=-1),
            event(U2, 8, 2, length=float("inf")),
            event(U2, 9, 2, source=1, length=119),
            event(U2, 10, 2, source=None, length=None, ratio=None),
        ]
        summary, _, _, segments = summarize(rows)
        expected = {
            "lt120": (1, 1, 1, 1),
            "120_to_lt240": (3, 1, 0, 1),
            "ge240": (2, 1, 1, 1),
            "zero_or_unknown": (4, 4, 4, 2),
        }
        by_key = {(r["source"], r["length_segment"]): r for r in segments}
        for name, counts in expected.items():
            row = by_key["recommendation", name]
            self.assertEqual(tuple(row[k] for k in ("listen_rows", "N", "L", "eligible_users")), counts)
        mid = by_key["recommendation", "120_to_lt240"]
        self.assertEqual(mid["ratio_missing_rows"], 1)
        self.assertEqual(mid["ratio_missing_over_listen_rows"], 1 / 3)
        unknown = by_key["recommendation", "zero_or_unknown"]
        self.assertEqual(tuple(unknown[k] for k in ("length_missing_rows", "length_zero_rows", "length_invalid_rows")),
                         (1, 1, 2))
        self.assertEqual(unknown["length_missing_over_listen_rows"], 1 / 4)
        self.assertIsNone(by_key["organic", "ge240"]["ratio_missing_over_listen_rows"])
        self.assertEqual(by_key["unknown", "zero_or_unknown"]["ratio_missing_over_listen_rows"], 1)
        self.assertEqual(by_key["organic", "lt120"]["N"], 1)
        for source in d0.EVENT_SOURCES:
            totals = rows_by_source(summary)[source]
            for key in (*d0.LENGTH_QUALITY_COUNTS, "N", "L"):
                self.assertEqual(totals[key], sum(r[key] for r in segments if r["source"] == source))

    def test_export_uses_aggregate_columns_only(self):
        summary, exclusions, windows, segments = summarize(fixture())
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "output"
            d0.export(target, {"status": "fixture"}, {
                "summary.csv": summary, "exclusions.csv": exclusions, "time_windows.csv": windows,
                "length_segments.csv": segments,
            })
            for path in target.glob("*.csv"):
                with path.open(newline="") as stream:
                    reader = csv.DictReader(stream)
                    self.assertTrue({"uid", "item_id"}.isdisjoint(reader.fieldnames))
                    self.assertTrue(list(reader))
            self.assertEqual(json.loads((target / "manifest.json").read_text())["status"], "fixture")


@unittest.skipIf(pa is None, "PyArrow unavailable; install requirements-d0.txt")
class ParquetTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "fixture.parquet"
        self.rows = fixture()
        self.write_fixture(self.rows)

    def write_fixture(self, rows):
        types = (pa.int32(), pa.uint32(), pa.int32(), pa.string(),
                 pa.uint8(), pa.float64(), pa.float64(), pa.string())
        fields = [pa.array([r[i] for r in rows], type=dtype) for i, dtype in enumerate(types)]
        fields[3] = fields[3].dictionary_encode()
        pq.write_table(pa.Table.from_arrays(fields, names=COLUMNS), self.path, row_group_size=4)

    def invoke(self, *args, digest=None, expected_status=0):
        digest = digest or hashlib.sha256(self.path.read_bytes()).hexdigest()
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            status = d0.main([
                "--input", str(self.path), "--revision", "1" * 40, "--expected-sha256", digest, *args,
            ])
        self.assertEqual(status, expected_status, err.getvalue())
        return buf.getvalue() if status == 0 else err.getvalue()

    def test_full_fixture_in_batches_then_replay_shuffled(self):
        first, second = self.root / "one", self.root / "two"
        self.invoke("--output", str(first), "--batch-size", "2", "--cutoff", str(CUTOFF))
        random.Random(54).shuffle(self.rows)
        self.write_fixture(self.rows)
        self.invoke("--output", str(second), "--batch-size", "7", "--cutoff", str(CUTOFF))
        for name in ("summary.csv", "exclusions.csv", "time_windows.csv", "length_segments.csv"):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
        manifest = json.loads((first / "manifest.json").read_text())
        self.assertEqual(manifest["file_profile"]["rows"], len(self.rows))
        self.assertEqual(manifest["file_profile"]["timestamp_min"], 1)
        self.assertEqual(manifest["file_profile"]["timestamp_max"], CUTOFF)
        self.assertEqual(manifest["cohort_counts"]["sampled_users"], 3)
        self.assertEqual(manifest["cohort_counts"]["early_invalid_uid_rows"], 2)
        self.assertEqual(manifest["cohort_counts"]["late_sampled_rows"], 2)
        self.assertEqual(manifest["cohort_counts"]["sampled_undated_listen_rows"], 3)
        self.assertEqual(manifest["duplicate_columns"], list(COLUMNS))
        eligible, _ = reference(self.rows)
        with (first / "summary.csv").open(newline="") as stream:
            summary = rows_by_source(csv.DictReader(stream))
        for flag, source in enumerate(("recommendation", "organic")):
            self.assertEqual(int(summary[source]["N"]), len(eligible[flag]))
            self.assertEqual(int(summary[source]["L"]), sum(plus for _, _, plus in eligible[flag]))

    def test_inspection_only_and_expanded_cohort(self):
        inspection = json.loads(self.invoke("--inspect", "--cutoff", str(CUTOFF)))
        counts = inspection["file_profile"]
        early = [r for r in self.rows if r[2] is not None and 0 <= r[2] < CUTOFF]
        self.assertEqual(counts["early_rows"], len(early))
        self.assertEqual(counts["late_rows"], 2)
        self.assertNotIn("cohort_counts", inspection)
        out = self.root / "expanded"
        self.invoke("--output", str(out), "--cutoff", str(CUTOFF), "--cohort", "5")
        manifest = json.loads((out / "manifest.json").read_text())
        self.assertEqual(manifest["cohort_counts"]["sampled_users"], 4)

    def test_wrong_digest_bad_schema_and_corrupt_file_publish_nothing(self):
        out = self.root / "failed"
        args = ("--output", str(out), "--cutoff", str(CUTOFF))
        self.assertIn("SHA-256", self.invoke(*args, digest="0" * 64, expected_status=1))
        self.assertFalse(out.exists())
        pq.write_table(pa.table({"timestamp": [1]}), self.path)
        self.assertIn("Missing", self.invoke(*args, expected_status=1))
        self.assertFalse(out.exists())
        self.path.write_bytes(b"not a parquet file")
        self.invoke(*args, expected_status=1)
        self.assertFalse(out.exists())

    def test_manifest_commands_use_project_paths_and_keep_run_options(self):
        self.path = self.path.rename(self.root / "local name.parquet")
        out = self.root / "local results"
        self.invoke(f"--output={out}", "--cutoff", "20", "--window-cut=9",
                    "--cohort", "5", "--batch-size", "7")
        manifest = json.loads((out / "manifest.json").read_text())
        command = manifest["command"]
        self.assertNotIn(str(self.root), command)
        self.assertNotIn("local name", command)
        self.assertNotIn("local results", command)
        parts = shlex.split(command)
        self.assertEqual(parts[:2], ["python", "scripts/d0_parquet_audit.py"])
        replay = d0.parse_args(parts[2:])
        self.assertEqual(replay.input, Path("data/flat/50m/multi_event.parquet"))
        self.assertEqual(replay.output, Path("data/d0-replay-5pct"))
        self.assertEqual((replay.cutoff, replay.window_cut, replay.cohort, replay.batch_size), (20, [9], 5, 7))
        self.assertEqual(replay.expected_sha256, manifest["source_hash"]["value"])
        inspection = json.loads(self.invoke("--inspect", "--cutoff", "20"))
        self.assertNotIn(str(self.root), inspection["command"])
        self.assertTrue(d0.parse_args(shlex.split(inspection["command"])[2:]).inspect)

    def test_manifest_replays_with_published_report_present(self):
        published = self.root / "reports/d0"
        self.invoke("--output", str(published), "--cutoff", str(CUTOFF))
        originals = {path.name: path.read_bytes() for path in published.iterdir()}
        manifest = json.loads(originals["manifest.json"])
        replay_args = shlex.split(manifest["command"])[2:]
        replay = d0.parse_args(replay_args)
        with chdir(self.root):
            replay.input.parent.mkdir(parents=True)
            replay.input.write_bytes(self.path.read_bytes())
            stderr = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                self.assertEqual(d0.main(replay_args), 0, stderr.getvalue())
            self.assertEqual({path.name: path.read_bytes() for path in published.iterdir()}, originals)
            for name, original in originals.items():
                if name.endswith(".csv"):
                    self.assertEqual((replay.output / name).read_bytes(), original)

    def test_expanded_cohort_respects_rss_threshold_without_partial_output(self):
        out = self.root / "expanded"
        args = ("--output", str(out), "--cutoff", "20", "--cohort", "5", "--batch-size", "32768")
        with patch.object(d0, "peak_rss_bytes", return_value=1037 * 1024**2):
            error = self.invoke(*args, "--max-rss-mib", "1024", expected_status=1)
            self.assertIn("Peak RSS exceeded 1024 MiB", error)
            self.assertFalse(out.exists())
            self.invoke(*args, "--max-rss-mib", "2048")
        manifest = json.loads((out / "manifest.json").read_text())
        self.assertEqual(manifest["cohort_percent"], 5)
        self.assertEqual(manifest["rss_threshold_mib"], 2048)
        self.assertEqual(d0.parse_args(shlex.split(manifest["command"])[2:]).max_rss_mib, 2048)
        self.assertTrue((out / "length_segments.csv").exists())

    def test_empty_input_and_reject_overwrite(self):
        self.write_fixture([])
        out = self.root / "empty"
        args = ("--output", str(out), "--cutoff", str(CUTOFF))
        self.invoke(*args)
        manifest = (out / "manifest.json").read_bytes()
        self.assertIn("already exists", self.invoke(*args, expected_status=1))
        self.assertEqual((out / "manifest.json").read_bytes(), manifest)


if __name__ == "__main__":
    unittest.main()
