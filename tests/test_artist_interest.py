"""Regression checks for artist group assignment and recommendation follow-up."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from listen_artist_interest import CUTOFF, DAY, Group, trace


class ArtistInterestTest(unittest.TestCase):
    def test_history_is_counted_in_distinct_days_and_same_track_is_excluded(self):
        t = CUTOFF
        events = [(t - 3 * DAY, 0, 1, 70), (t - 2 * DAY, 0, 1, 70),
                  (t - 2 * DAY + 5, 0, 1, 70), (t - DAY, 0, 1, 70),
                  (t, 0, 1, 55), (t, 1, 0, 30), (t + 5, 0, 0, 80),
                  (t + DAY, 1, 0, 80), (t + 2 * DAY, 1, 0, 20)]
        episode = trace(((1, item, ts, "listen", source, ratio, 200) for ts, item, source, ratio in events), [10, 10])[10]
        self.assertEqual(episode.cohort, "regular")
        group = Group()
        group.add(episode)
        response = group.export()
        self.assertEqual(response["episodes"], 1)
        self.assertEqual(response["reach"], [1, 1, 1])
        self.assertEqual(response["starts"], [1, 1, 0])
        self.assertEqual(response["plus"], [1, 0, 0])
        self.assertEqual(response["median_seconds"], [160, 40, None])
