import json
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq
except ModuleNotFoundError as error:
    if error.name not in ("numpy", "pyarrow"):
        raise
    np = pa = pq = None
else:
    with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts"), *sys.path]):
        from clean_yambda import clean
        import listen_album_signal as album_signal
        import listen_artist_rerank as rerank
        from listen_artist_slot import rank_one_slot
        from listen_catalog import DAY, summarize_user as summarize_catalog
        import listen_context_timing as context_timing
        import listen_temporary_taste as taste
        from listen_dislike_diagnostics import analyze_user as analyze_dislikes
        from listen_feedback import after, analyze_user
        from listen_return import CUTOFF, HORIZON, LAST_BIN, standardized_pp, summarize_user
        import listen_weekly_adaptation as weekly


@unittest.skipUnless(pa is not None, "Install requirements-research.txt")
class ReturnAnalysisTests(unittest.TestCase):
    def test_snapshot_deduplication_across_batches_preserves_reaction_nulls(self):
        raw = pa.table({
            "uid": pa.array([1] * 6, type=pa.uint32()),
            "timestamp": pa.array([1, 1, 1, 2, 3, 4], type=pa.uint32()),
            "item_id": pa.array([2, 3, 2, 2, 4, 5], type=pa.uint32()),
            "is_organic": pa.array([0, 0, 0, 1, 0, 0], type=pa.uint8()),
            "played_ratio_pct": pa.array([110, 100, 110, None, None, 0], type=pa.uint16()),
            "track_length_seconds": pa.array([200, 100, 200, None, 200, 200], type=pa.uint32()),
            "event_type": pa.array(["listen", "listen", "listen", "like", "listen", "listen"]).dictionary_encode(),
        })
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "raw.parquet", Path(directory) / "clean"
            pq.write_table(raw, source)
            clean(source, output, batch_size=2)
            cleaned = pq.read_table(output / "multi_event_clean.parquet")
            audit = json.loads((output / "audit.json").read_text())
        self.assertEqual(cleaned.column("played_ratio_pct").to_pylist(), [110, 100, None, 0])
        self.assertEqual(audit["exact_duplicate_extra_rows"], 1)
        self.assertEqual(audit["invalid_rows_after_deduplication"], 1)
        self.assertEqual(audit["retained_reactions"], 1)

    def test_return_time_and_first_index_eligibility(self):
        def row(item, t, ratio=100, source=0):
            return (1, item, t, "listen", source, ratio, 190)

        t = CUTOFF
        rows = [
            row(1, t - 1), row(1, t),
            row(2, t, 110), row(2, t, 110), row(2, t + HORIZON),
            row(3, t), row(3, t + HORIZON + 1),
            row(4, t), row(4, t, 110), row(4, t + 1),
            row(5, t, None), row(5, t + 1),
            row(6, LAST_BIN - HORIZON + 1),
            row(7, t, 110), row(7, t, 110),
        ]
        audit = Counter()
        counts = summarize_user(sorted(rows, key=lambda event: event[2]), audit)
        self.assertEqual(counts[0, 1].tolist(), [[1, 0], [2, 1]])
        self.assertEqual(counts[1, 1].tolist(), [[1, 0], [0, 0]])
        self.assertEqual(audit["excluded_conflict_or_undated"], 1)
        self.assertEqual(audit["excluded_unknown_or_invalid_index_fields"], 1)
        self.assertEqual(audit["eligible_pairs_recovered_by_exact_deduplication"], 2)

    def test_standardization_uses_above_100_group_weights(self):
        counts = np.array([[[100, 30], [10, 6]], [[100, 80], [30, 27]]])
        self.assertAlmostEqual(float(standardized_pp(counts)), 15.0)
        self.assertTrue(np.isnan(standardized_pp(np.array([[[0, 0], [10, 6]]]))))

    def test_reaction_lag_and_repeat_frequency_use_distinct_future_bins(self):
        t = CUTOFF
        rows = [
            (1, 10, t, "listen", 0, 110, 180),
            (1, 10, t, "dislike", 0, None, None),
            (1, 10, t + 1, "like", 0, None, None),
            (1, 10, t + 2, "listen", 0, 100, 180),
            (1, 10, t + 2, "listen", 0, 90, 180),
            (1, 10, t + 2, "listen", 0, 90, 180),
            (1, 10, t + 7, "unlike", 1, None, None),
            (1, 10, t + HORIZON, "listen", 0, 99, 180),
            (1, 10, t + HORIZON + 1, "listen", 0, 99, 180),
            (1, 20, t, "listen", 1, 85, 180),
            (1, 20, t + 1, "like", 1, None, None),
            (1, 20, t + 1, "unlike", 1, None, None),
        ]
        totals = {
            "audit": Counter(), "late_events": [Counter(), Counter()],
            "depth": [(Counter(), Counter(), Counter()) for _ in range(6)],
            "frequency": [[Counter(), Counter()] for _ in range(6)],
            "first_likes": [0, 0], "unlike_lag_bins": [Counter(), Counter()],
        }
        counts = analyze_user(rows, totals)
        self.assertEqual(after([t, t + HORIZON, t + HORIZON + 1], t), 1)
        self.assertEqual(totals["frequency"][1][1], {2: 1})
        self.assertEqual(totals["depth"][1][2]["dislike_same_bin"], 1)
        self.assertEqual(totals["depth"][1][2]["dislike_7d"], 0)
        self.assertEqual(totals["unlike_lag_bins"][0], {6: 1})
        self.assertEqual(totals["first_likes"], [1, 0])
        self.assertEqual(totals["audit"]["exact_duplicate_extra_rows"], 1)
        self.assertEqual(counts[1, 1, 0].tolist(), [1, 1])

    def test_catalog_exposure_precedes_followup_and_familiarity_uses_past_bins(self):
        def event(item, time, kind="listen"):
            return (1, item, time, kind, 0, 90, 180) if kind == "listen" else (1, item, time, kind, 0, None, None)

        t = CUTOFF
        artists = np.array([-1, 1, 1, 2, 2, 2, 3, 3])
        albums = np.array([-1, 1, 1, 2, 2, -1, -1, -1])
        audio = np.array([-1, 0, -1, 1, -1, -1, -1, -1])
        rows = [
            event(5, t - 5),
            event(1, t), event(1, t, "like"), event(1, t, "dislike"), event(1, t + 5, "dislike"),
            event(2, t + DAY + HORIZON),
            event(3, t), event(4, t + DAY),
            event(6, t), event(7, t),
        ]
        audit = Counter()
        scores, sound = summarize_catalog(rows, artists, albums, np.array([0, 2, 2]), audio, audit)
        self.assertEqual(scores[0, 2].tolist(), [[0, 0], [1, 1]])
        self.assertEqual(audit["excluded_album_other_track_before_landmark"], 1)
        self.assertEqual(scores[1, 1].tolist(), [[3, 0], [3, 1]])
        self.assertEqual(sound[0, 0].tolist(), [1, 1])

    def test_dislike_uses_pre_bin_artist_and_active_likes(self):
        def event(item, time, kind="listen", source=0):
            return (1, item, time, kind, source, 90, 180) if kind == "listen" else (1, item, time, kind, source, None, None)

        t = CUTOFF
        rows = [
            event(2, t - 20, source=1),
            event(3, t - 15, "like"), event(4, t - 10, "like"), event(5, t - 5, "like"),
            event(1, t), event(3, t, "unlike"),
            event(6, t), event(7, t, source=1),
            event(1, t + 5, "dislike"), event(6, t + HORIZON, "dislike"),
        ]
        artists = np.array([-1, 1, 1, 3, 4, 5, 2, 2])
        vectors = np.eye(8)
        vectors[1] = vectors[3]
        source, artists_result, profiles = analyze_dislikes(rows, artists, np.arange(8), vectors, Counter())
        self.assertEqual(source[2].tolist(), [[1, 0], [2, 2]])
        self.assertEqual(artists_result[2].tolist(), [[1, 1], [0, 0], [1, 1]])
        self.assertEqual(profiles, [(1.0, 3, 1), (0.0, 2, 1)])

    def test_weekly_reaction_boundary_and_history_are_chronological(self):
        t = weekly.FIRST_WEEK * weekly.WEEK + weekly.EARLY
        rows = [
            (1, 2, t - 5, "listen", 1, 100, 190),
            (1, 3, t - 5, "dislike", 0, None, None),
            (1, 3, t - 5, "dislike", 0, None, None),
            (1, 1, t, "listen", 0, 51, 190),
            (1, 4, t, "listen", 0, 50, 190),
            (1, 5, t, "listen", 1, 90, 190),
            (1, 3, t, "dislike", 0, None, None),
        ]
        audit = Counter()
        artists = np.array([-1, 7, 7, 10, 9, 9])
        weeks, quality = weekly.user_history(rows, artists, np.full(6, -1), np.empty((0, 8)), audit)
        actual = weeks[weekly.FIRST_WEEK]
        self.assertEqual(actual[[weekly.EARLY_D, weekly.D, weekly.N, weekly.L, weekly.FAMILIAR]].tolist(), [1, 1, 2, 1, 1])
        self.assertEqual(quality[1].tolist(), [[1, 0], [1, 1]])
        self.assertEqual(audit["exact_duplicate_extra_reactions"], 1)

    def test_weekly_comparison_matches_same_volume_and_uses_prior_weeks(self):
        weeks = np.zeros((weekly.LAST_WEEK + 1, 10))
        for w, count in enumerate([2, 4, 7, 5, 9], start=2):
            weeks[w, weekly.N] = 10
            weeks[w, weekly.L] = count
        weeks[4:7, weekly.EARLY_N] = [10, 20, 50]
        weeks[5:7, weekly.EARLY_D] = [2, 2]
        matched, exposed, control = weekly.paired_weeks(
            weeks, weekly.EARLY_D, 2, None, weekly.METRICS["listen_plus_pp"]
        )
        np.testing.assert_allclose(matched, [[40, 70, 20], [70, 50, 30]])
        self.assertEqual((exposed, control), (1, 1))

    def test_rerank_freezes_daily_history_and_checks_new_tracks_only(self):
        t = ((CUTOFF + rerank.DAY - 1) // rerank.DAY) * rerank.DAY
        artists = np.array([-1, 1, 1, 2, 2, 2, 3, 4, 5, 6, 7])

        def listen(item, ts, source=0, ratio=90):
            return (1, item, ts, "listen", source, ratio, 180)

        rows = [
            listen(1, t - 5, 1), listen(3, t, 1), listen(2, t + 5), listen(4, t + 5),
            listen(6, t + 5), listen(7, t + 5), listen(8, t + 5),
            listen(4, t + rerank.DAY), listen(5, t + rerank.DAY),
        ]
        audit = Counter()
        daily, delays, catalog = rerank.user_candidates(
            rows, artists, np.zeros((3, 3, 2), dtype=int), audit, np.bincount(artists[artists >= 0])
        )
        group = {track.item: track.history_group for track in daily[0]}
        self.assertEqual(group[2], 2)
        self.assertEqual(group[4], 0)
        self.assertTrue(daily[0][0].fresh_24h)
        self.assertFalse(daily[0][1].fresh_24h)
        self.assertEqual(audit["test_candidate_tracks"], 6)
        self.assertEqual(delays, [10, 5])
        self.assertEqual(catalog, delays)
        self.assertIsNone(rerank.first_other_after([(t, 3), (t + 1, 3), (t + HORIZON + 5, 4)], t, 3))

    def test_one_artist_slot_keeps_first_two_and_does_not_replace_existing_match(self):
        tracks = [
            rerank.Candidate(1, 1, 0, 0, 0, 0),
            rerank.Candidate(2, 2, 0, 0, 1, 0),
            rerank.Candidate(3, 3, 0, 0, 1, 0),
            rerank.Candidate(4, 4, 1, 2, 1, 0, True),
            rerank.Candidate(5, 5, 2, 2, 0, 1, True),
        ]
        control, variant = rank_one_slot(1, tracks, [0.7, 0.6, 0.5])
        self.assertEqual(control[:2], variant[:2])
        self.assertEqual(variant[2].item, 4)
        tracks[0].fresh_24h = True
        self.assertEqual(*rank_one_slot(1, tracks, [0.7, 0.6, 0.5]))

    def test_album_comparison_keeps_artist_anchor_and_excludes_same_bin(self):
        t = CUTOFF
        artists = np.array([-1, 1, 1, 1, 1, 2])
        albums = np.array([-1, 1, 1, 2, 1, 1])
        rows = [
            (1, 1, t, "listen", 1, 70, 180),
            (1, 4, t, "listen", 0, 90, 180),
            (1, 2, t + 5, "listen", 0, 75, 180),
            (1, 3, t + 10, "listen", 0, 50, 180),
            (1, 5, t + 15, "listen", 0, 100, 180),
        ]
        groups, state = album_signal.observe(rows, artists, albums, Counter())
        self.assertEqual(list(groups), [(1, 1, t, 1, 1)])
        self.assertEqual(groups[1, 1, t, 1, 1].tolist(), [[1, 0], [1, 1]])
        all_counts = np.zeros((2, 2, 2, 2), dtype=int)
        self.assertEqual(album_signal.compare_user(groups, all_counts, np.zeros_like(all_counts)), {(1, 1): 100.0})
        code, radix = album_signal.catalog_pairs(artists, albums)
        continuation = [Counter(), Counter()]
        delays = defaultdict(list)
        album_signal.record_followups(state, code, radix, continuation, delays)
        self.assertEqual(continuation[1]["same_album_listen_plus_7d"], 1)
        self.assertEqual(delays[1, "same_album"], [5])
        shallow_context = (1, 0, t - 5, 1, 1)
        groups[shallow_context] = np.array([[1, 0], [1, 0]])
        depth_totals = np.zeros((2, 2, 2), dtype=int)
        self.assertEqual(album_signal.compare_signal_depth(groups, artists, depth_totals), {1: 50.0})
        self.assertEqual(depth_totals[1].tolist(), [[2, 0], [2, 1]])

    def test_audio_shift_uses_strictly_prior_organic_choices(self):
        t = CUTOFF
        rows = [
            (1, 0, t, "listen", 1, 80, 180),
            (1, 1, t + 5, "listen", 1, 80, 180),
            (1, 2, t + 10, "listen", 1, 80, 180),
            (1, 3, t + 15, "listen", 1, 80, 180),
            (1, 4, t + 15, "listen", 0, 40, 180),
            (1, 4, t + 20, "listen", 0, 40, 180),
            (1, 5, t + 25, "listen", 0, 70, 180),
        ]
        vectors = np.array([[1, 0], [1, 0], [0, 1], [0, 1], [1, 0], [0, 1]], dtype=float)
        audit = Counter()
        shifts, ages = context_timing.audio_user(rows, np.arange(len(vectors)), vectors, audit)
        self.assertEqual(audit["observed_context_shifts"], 1)
        self.assertEqual(shifts[0, 1].tolist(), [[1, 0], [1, 1], [0, 0]])
        self.assertEqual(ages[0, 2].tolist(), [2, 1])
        self.assertEqual(context_timing.matched_effect(shifts), -100.0)

    def test_taste_burst_uses_pre_burst_history_and_two_disjoint_day_windows(self):
        t = CUTOFF
        rows = []
        for d in range(1, 7):
            for offset in (0, 5):
                rows.append((1, 0, t - d * DAY + offset, "listen", 1, 40, 180))
        rows.extend([
            (1, 1, t, "listen", 1, 70, 180),
            (1, 2, t + 5, "listen", 1, 80, 180),
            (1, 3, t + 5, "listen", 0, 80, 180),
            (1, 4, t + DAY + 5, "listen", 1, 90, 180),
            (1, 0, t + DAY + 10, "listen", 1, 90, 180),
            (1, 3, t + DAY + 10, "listen", 0, 90, 180),
        ])
        vectors = np.array([[0, 1], [1, 0], [1, 0], [1, 0], [1, 0]], dtype=float)
        audit = Counter()
        episodes = taste.collect_user(sorted(rows, key=lambda row: row[2]), np.arange(len(vectors)), vectors, audit)
        self.assertEqual(audit["burst_rare"], 1)
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0].counts.tolist(), [[1, 1, 0, 0], [1, 0, 1, 1]])
        self.assertEqual(taste.episode_metric(episodes[0], "organic").tolist(), [100.0, 0.0])
        self.assertIsNone(taste.episode_metric(episodes[0], "recommendation"))
