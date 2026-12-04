import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from objectnav_rssi_wall_match import distance_loss, interval_peak, wall_match


class LocalMap:
    def __init__(self, gap=0.0, crossings=(0, 0, 0)):
        self.gap = gap
        self.crossings = crossings

    def trace(self, starts, ends, *, occupied_length=False):
        if occupied_length:
            return np.array([self.crossings]), np.zeros((1, 3)), np.zeros((1, 3))
        return np.zeros((1, 2)), np.full((1, 2), self.gap)


class WallMatchTests(unittest.TestCase):
    def setUp(self):
        self.ap = np.array([0.0, 0.0])
        self.anchors = np.array([[2.0, 0.0], [2.5, 0.0]])
        self.target = np.array([[3.0, 0.0]])
        readings = -48.0 - distance_loss(self.ap, self.anchors)
        self.cells = dict(enumerate(zip(self.anchors, readings)))
        self.clear = -48.0 - distance_loss(self.ap, self.target)[0]

    def test_known_clear_bridge_matches_normalized_samples(self):
        result, = wall_match(self.cells, self.target, self.ap, LocalMap())
        self.assertEqual(result["same_count"], 2)
        self.assertAlmostEqual(result["same_side_dbm"], self.clear)

    def test_unknown_bridge_remains_insufficient(self):
        result, = wall_match(self.cells, self.target, self.ap, LocalMap(gap=1.0))
        self.assertIsNone(result["same_side_dbm"])
        self.assertAlmostEqual(result["wall_ray_dbm"], self.clear)

    def test_relative_crossing_adjustment_only_applies_difference(self):
        result, = wall_match(self.cells, self.target, self.ap, LocalMap(crossings=(1, 0, 0)))
        self.assertIsNone(result["same_side_dbm"])
        self.assertAlmostEqual(result["wall_ray_relative_dbm"], self.clear - 8.0)

    def test_separate_modes_are_not_averaged(self):
        estimate, mass = interval_peak(np.array([-60.0, -59.0, -68.0]), np.array([2.0, 2.0, 1.0]))
        self.assertAlmostEqual(estimate, -59.5)
        self.assertAlmostEqual(mass, 0.8)


if __name__ == "__main__":
    unittest.main()
