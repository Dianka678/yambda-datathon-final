"""Check time and track boundaries in the weekly artist view."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from listen_weekly_artist import DAY, WEEK, episodes


class WeeklyArtistTest(unittest.TestCase):
    def test_only_first_weekly_anchor_and_other_tracks_within_one_day(self):
        anchor = WEEK - 5
        events = [
            (anchor, 0, 1, 60), (anchor, 1, 0, 90),
            (anchor + 5, 0, 0, 90), (anchor + DAY, 1, 1, 90),
            (anchor + DAY + 5, 2, 0, 30), (anchor + 3 * DAY, 1, 1, 90),
        ]
        rows = ((1, item, ts, "listen", source, ratio, 200) for ts, item, source, ratio in events)
        self.assertEqual(dict(episodes(rows, [10, 10, 10])), {0: (False, True), 1: (True, False)})
