"""Check trigger, historical cohorts and next-day bins for artist bursts."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from listen_artist_bursts import CUTOFF, DAY, classify, episodes


class ArtistBurstsTest(unittest.TestCase):
    def test_requires_two_different_tracks_and_no_same_bin_order(self):
        t = CUTOFF
        self.assertIsNone(classify([(t - 5, 1, 1, 70, 200), (t, 1, 1, 90, 200)]))
        self.assertIsNone(classify([(t, 1, 1, 70, 200), (t, 2, 1, 80, 200)]))

    def test_counts_next_day_separately_from_first_day(self):
        t = CUTOFF
        events = [(t - 15, 0, 1), (t, 1, 1), (t + DAY, 2, 0), (t + DAY + 5, 2, 1)]
        history = ((1, item, ts, "listen", source, 80, 200) for ts, item, source in events)
        [(cohort, followup)] = list(episodes(history, [10, 10, 10]))
        self.assertEqual(cohort, "isolated")
        self.assertEqual(dict(followup), {(0, 0): [(80, 200)], (1, 1): [(80, 200)]})

    def test_regular_requires_distinct_prior_days(self):
        t = CUTOFF
        history = [(t - d * DAY, 0, 1, 70, 200) for d in (12, 10, 7)]
        history.extend([(t - 20, 0, 1, 80, 200), (t, 1, 1, 80, 200)])
        self.assertEqual(classify(history), (t, "regular"))
