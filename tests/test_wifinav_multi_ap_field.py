import unittest

import numpy as np

from wifinav_multi_ap_field import associations, fields, layouts, replay


class TestConcurrentAPs(unittest.TestCase):
    def test_link_budget_and_envelope(self):
        gains = [[-75., -103.], [-85., -100.], [-60., -97.], [-75., -84.]]
        powers = [15., 12., 0., 10.]
        rss = fields(gains, powers)
        np.testing.assert_array_equal(rss.max(axis=0), [-60., -74.])
        np.testing.assert_array_equal(rss.argmax(axis=0), [0, 3])
        np.testing.assert_array_equal(rss[0], [-60., -88.])

    def test_off_and_zero_are_distinct(self):
        grid = list(layouts(3, None, [0., 15., 21.]))
        self.assertEqual(len(grid), 63)
        self.assertIn(([2], [0.]), grid)
        self.assertNotIn(([], []), grid)
        self.assertEqual(list(layouts(2, [[15., 7.]], None)), [([0, 1], [15., 7.])])

    def test_invalid_layouts(self):
        for powers in ([], [float("inf")], [1., 2.]):
            with self.assertRaises(ValueError):
                fields([[-41.]], powers)
        with self.assertRaises(ValueError):
            list(layouts(2, [[15.]], None))
        with self.assertRaises(ValueError):
            list(layouts(2, None, [15., 15.]))
        with self.assertRaises(ValueError):
            associations(np.ones((2, 3)), 0, -1.)

    def test_margin_and_tie(self):
        rss = np.array([[-62., -60., -65., -61., -56.],
                        [-63., -58., -62., -61., -60.]])
        events = associations(rss, 0, 3.)
        np.testing.assert_array_equal(events["fixed"], [0]*5)
        np.testing.assert_array_equal(events["ideal"], [0, 1, 1, 0, 0])
        np.testing.assert_array_equal(events["hysteresis"], [0, 0, 1, 1, 0])

    def test_revisit_uses_current_ap_not_cell_history(self):
        rss = np.array([[-74., -90.], [-76., -68.]])
        pts = np.array([[0., 0.], [1., 0.], [1., 1.], [0., 0.]])
        walk = (pts, np.array([0, 1, 0]), np.array([1., 1., 2.**.5]))
        result, trace = replay((walk, walk), rss, 0, 3., np.array([42, 46]))
        np.testing.assert_array_equal(trace["shortest_hysteresis_ap"], [42, 46, 46])
        np.testing.assert_array_equal(trace["detour_hysteresis_ap"], [42, 46, 46])
        self.assertEqual(result["hysteresis"]["shortest"]["handoffs"], 1)
        self.assertAlmostEqual(result["hysteresis"]["shortest"]["peak"], 2.**.5)
        self.assertEqual(result["ideal"]["shortest"]["peak"], 0.)

    def test_single_ap_reduces_to_frozen_and_preserves_strict_threshold(self):
        rss = np.array([[-75., -80.]])
        pts = np.array([[0., 0.], [1., 0.], [3., 0.]])
        walk = (pts, np.array([0, 1]), np.array([1., 2.]))
        result, _ = replay((walk, walk), rss, 0, 3., np.array([20]))
        self.assertEqual(result["fixed"], result["ideal"])
        self.assertEqual(result["fixed"], result["hysteresis"])
        self.assertEqual(result["fixed"]["shortest"]["peak"], 2.)
        self.assertEqual(result["fixed"]["choice"], "shortest")


if __name__ == "__main__":
    unittest.main()
