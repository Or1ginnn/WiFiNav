"""Validate continuous support independently from the nearest grid mask."""
import unittest

import numpy as np

from wifinav_stage1_support import ground_points, split_surfaces, summarize


class TestStage1Support(unittest.TestCase):
    def test_both_windings_and_degenerate_triangle(self):
        floor = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
        wall = floor[:, [0, 2, 1]]
        horizontal, steep = split_surfaces(np.stack([floor, floor[::-1], wall, floor*0]))
        np.testing.assert_array_equal(horizontal, [floor, floor[::-1]])
        np.testing.assert_array_equal(steep, [wall])

    def test_antenna_to_floor_transform(self):
        points = ground_points(np.array([[1., 3.6, -5.], [0., -.4, 2.]]), .6)
        np.testing.assert_allclose(points, [[1., 5., 3.], [0., -2., -1.]])

    def test_independent_mask_counts_and_exact_run(self):
        grid = np.array([True, False, False, True, False])
        exact = np.array([False, False, True, True, False])
        counts, longest = summarize(grid, exact, np.array([.02, .015, .01, .02, .012]), 2)
        self.assertAlmostEqual(longest, .035)
        self.assertEqual(counts['exact_missing_links'], 6)
        self.assertEqual(counts['either_missing_links'], 8)
        self.assertEqual(counts['both_missing'], 2)
        self.assertEqual(counts['exact_only_missing'], 1)
        self.assertEqual(counts['grid_only_missing'], 1)
        self.assertEqual(counts['both_valid'], 1)

    def test_invalid_or_truncated_mask(self):
        with self.assertRaises(ValueError):
            summarize(np.array([True, False]), np.array([True]), np.array([.02]), 1)
        with self.assertRaises(ValueError):
            summarize(np.array([True]), np.array([1]), np.array([.02]), 1)


if __name__ == '__main__':
    unittest.main()
