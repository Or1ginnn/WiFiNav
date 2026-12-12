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
