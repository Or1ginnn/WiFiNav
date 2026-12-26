import unittest

import numpy as np

from wifinav_5g_spatial_transfer import detours, fit_except, isolate, nexus4_positions


class SpatialTransferTest(unittest.TestCase):
    def setUp(self):
        # First two rows are near interiors of distinct segments on different devices.
        # The third lies on a fictitious chord between those walks and must stay.
        self.xy = np.array([[1, .25], [1, 1.8], [2, 1], [3, 0], [3, 1],
                            [3, 2], [3, 3], [3, 4], [3, 5]], float)
        self.rss = np.arange(len(self.xy), dtype=float)[:, None] - 60
        self.paths = {name: ((self.xy, self.rss), np.array([[0., y], [2., y]]), np.ones((2, 1)))
                      for name, y in (("Nexus4_Test1", 0.), ("Nexus5_loop", 2.))}

    def test_excludes_line_not_just_samples_before_location_estimation(self):
        filtered, counts = isolate(self.paths, .25)
        for (xy, rss), _, _ in filtered.values():
            np.testing.assert_array_equal(xy, self.xy[2:])
            np.testing.assert_array_equal(rss, self.rss[2:])
        self.assertEqual(counts["Nexus5"]["outside_buffer"], 7)
        self.assertEqual(counts["Nexus4"]["min_distance_m"], 1.)

    def test_original_control_keeps_all_references(self):
        filtered, _ = isolate(self.paths, None)
        np.testing.assert_array_equal(filtered["Nexus4_Test1"][0][0], self.xy)

    def test_nexus4_proxy_and_receiver_specific_anchors(self):
        (_, _), walk, actual = self.paths["Nexus5_loop"]
        other_xy = self.xy + .05
        other_rss = self.rss[::-1]
        self.paths["Nexus5_loop"] = ((other_xy, other_rss), walk, actual)
        filtered, _ = isolate(self.paths, None)
        data = nexus4_positions(filtered)
        source, _, y, anchors, points = data["Nexus5"][0]
        np.testing.assert_array_equal(source, data["Nexus4"][0][0])
        np.testing.assert_array_equal(points, other_xy)
        np.testing.assert_array_equal(y, other_rss[:, 0])
        self.assertEqual(anchors[0], np.argmin(np.linalg.norm(other_xy - source, axis=1)))
        self.assertEqual(len(set(anchors)), 6)

    def test_invalid_radius_and_too_few_anchors(self):
        for radius in (-1, float("nan"), float("inf"), 2):
            with self.assertRaises(ValueError):
                isolate(self.paths, radius)
        self.rss[2:4] = np.nan
        with self.assertRaises(ValueError):
            isolate(self.paths, .25)

    def test_shared_propagation_excludes_target_on_both_receivers(self):
        rng = np.random.default_rng(12)
        x = np.column_stack((np.ones(30), rng.normal(size=(30, 4))))
        data = {dev: [(None, x, x[:, 1] * strength, None, None) for strength in (2., 5.)]
                for dev in ("Nexus4", "Nexus5")}
        fits = fit_except(data, 1)
        for dev in data:
            data[dev][1][2][:] = rng.normal(size=30) * 40.
        changed = fit_except(data, 1)
        for size in (2, 3, 5):
            np.testing.assert_array_equal(fits[size], changed[size])
            self.assertAlmostEqual(fits[size][0], 2.)

    def test_empty_detours(self):
        self.assertEqual(detours([]), [])


if __name__ == "__main__":
    unittest.main()
