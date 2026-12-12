import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from wifinav_v2_route5 import solve_verified, score, shortcuts, CONFIG


class FineGrid(unittest.TestCase):
    def test_bad_shortcut_removal(self):
        routes = [([0, 2], (0, 0, 1)), ([0, 1, 2], (0, 0, 3))]
        def search(blocked):
            return routes[int((0, 2) in blocked)]
        path, value, blocked = solve_verified(search, lambda a,b: b-a==1, set())
        self.assertEqual((path, value), routes[1])
        self.assertEqual(blocked, {(0,2)})

    def test_cost_and_unknown(self):
        self.assertEqual(score([(-67, 1.), (-75, 1.), (-76, .25), (float('nan'), .5)]),
                         (750000000, 1750000000, 2750000000))
        self.assertEqual(CONFIG['grid_m'], .05)

    def test_chord_proposals(self):
        self.assertEqual(list(shortcuts([(0,0,0),(0,0,.1),(.1,0,.1)],[0,1,2])), [(0,2)])
        self.assertEqual(list(shortcuts([(0,0,0),(0,0,.1),(0,0,.2)],[0,1,2])), [])

    def test_gate_and_exposure_are_separate(self):
        from audit_wifinav_route5 import stats
        a = dict(length=4., severe=3., weak=3., no_path=0., longest=1.5, known_longest=1.5)
        b = dict(a, length=6., severe=2.1, longest=2.1, known_longest=1., no_path=1.1)
        row = dict(scene='s', floor='L1', geo=a, old=a, radio=b,
                   legacy_longest=1.5, sampled=[a,b])
        totals = stats([row])
        self.assertEqual(totals['severe_50cm'],1)
        self.assertEqual(totals['lost'],1)
        self.assertEqual(totals['radio']['uncertain'],1)
        self.assertEqual(totals['sensitive'], [1,0])
