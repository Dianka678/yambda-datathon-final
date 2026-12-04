"""Check the switch rules and the delay between source-specific starts."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from listen_switch_followup import CUTOFF, DAY, switches


class SwitchFollowupTest(unittest.TestCase):
    def test_observes_new_artist_by_each_source_and_excludes_an_exact_repeat(self):
        events = [(CUTOFF - 20, 0, 0), (CUTOFF, 1, 1), (CUTOFF + 5, 0, 0),
                  (CUTOFF + 10, 1, 0), (CUTOFF + 20, 2, 1), (CUTOFF + 50, 3, 0)]
        history = ((1, item, ts, "listen", source, 70, 180) for ts, item, source in events)
        self.assertEqual(list(switches(history, [100, 200, 200, 200])),
                         [("recommendation", "different_artist", 50, 20)])

    def test_requires_recent_preceding_artist(self):
        events = [(CUTOFF - DAY - 5, 0, 0), (CUTOFF, 1, 1)]
        history = ((1, item, ts, "listen", source, 70, 180) for ts, item, source in events)
        self.assertEqual(list(switches(history, [100, 200])), [])
