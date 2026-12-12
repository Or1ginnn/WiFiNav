import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from audit_wifinav_route20 import certify, bill


class CheckRoute(unittest.TestCase):
    def test_lexicographic_revisit(self):
        edges = [(0, 1), (1, 3), (2, 0), (3, 2), (0, 3)]
        weights = [(0, 4, 5), (0, 0, 3), (0, 2, 10), (0, 1, 10), (1, 1, 1)]
        path, cost = certify(5, edges, weights, 0, 3)
        self.assertEqual(path, [0, 2, 3])
        self.assertEqual(cost, (0, 3, 20))
        self.assertEqual(bill(path, {tuple(sorted(k)): v for k, v in zip(edges, weights)}), cost)

    def test_length_tie_break_and_zero_edge(self):
        edges = [(0, 1), (1, 2), (0, 2)]
        weights = [(0, 0, 0), (1, 3, 4), (1, 3, 6)]
        self.assertEqual(certify(3, edges, weights, 0, 2), ([0, 1, 2], (1, 3, 4)))

    def test_missing_edge(self):
        with self.assertRaises(KeyError):
            bill([0, 2], {(0, 1): (0, 0, 1)})


class TestCells(unittest.TestCase):
    def test_middle_cell_and_unique_tie(self):
        from check_wifinav_cell_boundaries import spans
        sites = [(3, 0., 0.), (2, 1., 0.), (1, 2., 0.), (4, 1., 1.)]
        self.assertEqual(list(spans((0., 0.), (2., 0.), sites)),
                         [(3, .25), (2, .5), (1, .25)])
        self.assertEqual(list(spans((2., 0.), (0., 0.), sites)),
                         [(1, .25), (2, .5), (3, .25)])

    def test_split_invariance(self):
        from check_wifinav_cell_boundaries import spans
        sites = [(0, .2, .1), (1, .5, .1), (2, .9, .04)]
        def distance(left, right):
            return sum((right-left)*w for k, w in spans((left, 0.), (right, 0.), sites) if k == 1)
        self.assertAlmostEqual(distance(0., 1.), distance(0., .64)+distance(.64, 1.))

    def test_unknown_and_continuous(self):
        from check_wifinav_cell_boundaries import summarize
        parts = {(0, 1): [(-75., 1.), (-76., 2.)], (1, 2): [(float('nan'), 1.), (-67., 1.)]}
        for path in ([0, 1, 2], [2, 1, 0]):
            self.assertEqual(summarize(path, parts), [3., 4., 5., 1., 3.])
