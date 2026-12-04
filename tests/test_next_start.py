"""Regression checks for the 24-hour transition denominator and ties."""

from collections import Counter, defaultdict
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from listen_next_start import CUTOFF, DAY, LAST_BIN, WEEK, count_user
from listen_week_signal import next_choices


class NextStartTest(unittest.TestCase):
    def counts(self, events, weekly=None):
        rows = [(1, item, t, "listen", source, 70, 150) for t, item, source in events]
        result = {"organic": Counter(), "recommendation": Counter()}
        anchors = count_user(rows, [10, 20, 10, -1, 30], [0, 1, 0, -1, 1], np.eye(2), result, weekly)
        self.assertEqual(anchors, sum(sum(counts.values()) for counts in result.values()))
        return result

    def test_later_start_at_24_hours_is_included_and_same_track_can_change_source(self):
        result = self.counts([(CUTOFF, 0, 1), (CUTOFF + DAY, 1, 0), (CUTOFF + DAY + 5, 1, 1)])
        self.assertEqual(result["organic"], {("recommendation", "different_artist", "different"): 1})
        self.assertEqual(result["recommendation"], {("organic", "same_track", "same_track"): 1})

    def test_tie_censoring_and_start_outside_horizon(self):
        result = self.counts([(CUTOFF - 5, 4, 0), (CUTOFF, 4, 1), (CUTOFF + 10, 0, 0),
                              (CUTOFF + 15, 1, 1), (CUTOFF + 15, 2, 0), (LAST_BIN - DAY, 3, 1)])
        self.assertEqual(result["recommendation"], {("ambiguous", "unknown", "unknown"): 1})
        self.assertEqual(result["organic"], {("none", "unknown", "unknown"): 1})
        late = self.counts([(LAST_BIN - DAY + 5, 0, 1)])
        self.assertEqual(sum(late["organic"].values()), 0)

    def test_missing_vector_is_not_classified_as_different(self):
        result = self.counts([(CUTOFF, 0, 1), (CUTOFF + 5, 3, 0)])
        self.assertEqual(result["organic"], {("recommendation", "unknown", "unknown"): 1})

    def test_week_follows_the_anchor_and_can_cross_the_cutoff(self):
        weekly = defaultdict(lambda: {"organic": Counter(), "recommendation": Counter()})
        result = self.counts([(WEEK - 5, 0, 1), (WEEK, 1, 0), (CUTOFF, 2, 1)], weekly)
        self.assertEqual(weekly[0]["organic"], {("recommendation", "different_artist", "different"): 1})
        self.assertEqual(weekly[1]["recommendation"], {("none", "unknown", "unknown"): 1})
        self.assertEqual(weekly[CUTOFF // WEEK]["organic"], result["organic"])
        self.assertFalse(result["recommendation"])

    def test_next_source_by_depth_keeps_missing_next_start_in_denominator(self):
        events = [(WEEK - 10, 3, 1, 45), (WEEK, 3, 0, 50), (WEEK + 5, 1, 0, 50),
                  (WEEK + 10, 2, 1, 90), (WEEK + 15, 0, 0, 51)]
        rows = ((1, item, ts, "listen", source, ratio, 200) for ts, item, source, ratio in events)
        counts = next_choices(rows, WEEK, 2 * WEEK)
        self.assertEqual(counts["short"], {"organic": 1})
        self.assertEqual(counts["deep"], {"none": 1})
