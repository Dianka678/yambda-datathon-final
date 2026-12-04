"""Check the lookback and source rules for artist features."""

from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ml"))
from train_artist_depth import BASE, DAY, association, examples


class ArtistDepthSignalsTest(unittest.TestCase):
    def test_uses_prior_organic_artist_and_excludes_current_bin(self):
        t = 8 * DAY
        artists = [10, 10, 20, 10, 10, -2]
        history = [
            (t - DAY, 0, 1, 90),
            (t - 10, 2, 1, 70),
            (t, 1, 0, 70), (t, 3, 1, 80),
            (t + 5, 4, 0, 60),
            (t + 10, 5, 0, 50),
        ]
        rows = ((1, item, ts, "listen", source, ratio, 239) for ts, item, source, ratio in history)
        index, features = examples(rows, artists)
        self.assertEqual(index[:, 1].tolist(), [t + 5, t + 10])
        self.assertEqual(features[0, len(BASE):].tolist(), [5, 1, 1])
        self.assertTrue(np.isnan(features[1, len(BASE)]))
        self.assertEqual(index[:, 2].tolist(), [1, 0])

    def test_another_artist_choice_does_not_reset_same_artist_interval(self):
        t = 8 * DAY
        history = [(t - DAY, 0, 1, 70), (t - 5, 1, 1, 80), (t, 2, 0, 50)]
        rows = ((1, item, ts, "listen", source, ratio, 240) for ts, item, source, ratio in history)
        index, features = examples(rows, [15, 20, 15])
        self.assertEqual(features[0, 1], 5)
        self.assertEqual(features[0, len(BASE):].tolist(), [DAY, 1, 1])
        self.assertEqual(index[0, 2], 0)

    def test_paired_comparison_gives_each_listener_equal_weight(self):
        uid = np.array([1, 1, 1, 1, 2, 2])
        target = np.array([1, 1, 1, 0, 0, 1])
        result = association(uid, target, np.zeros_like(uid), np.ones_like(uid, dtype=bool),
                             np.array([5, 5, 5, np.nan, 5, np.nan]))
        self.assertEqual(result["paired_users"], 2)
        self.assertAlmostEqual(result["paired_difference_pp"], 0)
        self.assertGreater(result["phi"], 0)
