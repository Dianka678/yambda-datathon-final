"""Check that the shortlist uses history from before the recommendation."""

from collections import Counter
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from listen_next_organic_artist import CUTOFF, DAY, forecast_rows, score


class NextOrganicArtistTest(unittest.TestCase):
    def test_history_and_horizon(self):
        t = CUTOFF
        events = [
            (t - 10, 0, 1), (t - 5, 1, 1), (t, 2, 0),
            (t + 30, 3, 1), (t + 2 * DAY, 4, 0), (t + 3 * DAY + 5, 3, 1),
        ]
        history = ((1, item, ts, "listen", source, 55, 180) for ts, item, source in events)
        popular, exclusions = Counter(), Counter()
        result = list(forecast_rows(history, [10, 20, 10, 30, 20], popular, exclusions))
        self.assertEqual(result, [((20, 10), 10, 30)])
        self.assertEqual(popular, {10: 1, 20: 1})
        self.assertEqual(exclusions, {"no_organic": 1})

    def test_promotion_replaces_the_third_slot_only(self):
        result = score([(1, (10, 11, 12), 13, 13), (2, (10, 11, 12), 13, 12)], (30, 31, 32))
        self.assertEqual(result["hits"], {"popular": 0, "history": 1, "history_and_current_artist": 1})
        self.assertEqual(result["changed_lists"]["n"], 2)
