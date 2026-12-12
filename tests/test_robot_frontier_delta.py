import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from robot_frontier_delta import History, METHODS, weighted_median


class Blank:
    def paths(self, pts, end):
        return np.zeros((len(pts), 3))


def add(h, step, x, db, angle=None, ap=None):
    h.observe(step, [x, 0], db, angle, dict(step=step, xy_m=ap,
              status="unavailable" if ap is None else "confirmed"))


class DeltaTest(unittest.TestCase):
    def test_zero_packets_and_no_ap(self):
        h = History()
        add(h, 0, 0, None)
        self.assertIsNone(h.frame(Blank()))
        add(h, 3, 1, -63.)
        encoded = h.frame(Blank()).encode([2, 0])
        for name in METHODS:
            self.assertEqual(encoded[name][0], -63.)
            self.assertTrue(np.isfinite(encoded[name][1]).all())

    def test_relative_sign_and_mask(self):
        h, other = History(), History()
        add(h, 0, 0, -60., 0., [2., 0.])
        add(other, 0, 0, -60.)
        active = h.frame(Blank()).encode([1, 0])
        self.assertEqual(active["A"], other.frame(Blank()).encode([1, 0])["A"])
        self.assertAlmostEqual(active["B"][0], -60 + 20*np.log10(2))

    def test_warmup_and_causal_calibration(self):
        h = History()
        add(h, 0, 0, -60.)
        add(h, 18, 1, -64.)
        self.assertFalse(h.good[0]["residuals"])
        a = h.frame(Blank()).encode([1, 0])
        add(h, 21, 2, -68., 1., [2., 0.])
        self.assertEqual(h.good[0]["residuals"], [-8.])
        self.assertEqual(a["D"][0], -64.)
        with self.assertRaises(ValueError):
            h.observe(24, [1, 0], -60., None, dict(step=27))
        with self.assertRaises(ValueError):
            add(h, 21, 2, -70.)

    def test_stable_weighted_vote(self):
        self.assertEqual(weighted_median(np.array([-99., -58., -50.]), np.array([1, 3, 1])), -58.)


if __name__ == "__main__":
    unittest.main()
