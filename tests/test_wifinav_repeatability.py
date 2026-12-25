import unittest

import numpy as np

from wifinav_repeatability import contrast, describe


class RepeatabilityTests(unittest.TestCase):
    def test_same_site(self):
        values = np.column_stack((np.arange(-80, -70), np.full(10,-72.)))
        exact = np.mean([abs(q-p) for i,p in enumerate(values) for q in values[i+1:]],axis=0)
        result = describe(values)
        np.testing.assert_allclose(result[:, 2], exact)
        np.testing.assert_allclose(result[:, 3:], [[-78., -73.],[-72., -72.]])

    def test_same_direction(self):
        values = np.array([[-75., 1., 2., -77., -73., pred] for pred in [-83.,-82.,-70.,-67.]])
        result = contrast(values)
        self.assertEqual(result["persistent_gt5"],2)
        self.assertEqual(result["half_threshold_disagreements"],4)
        self.assertAlmostEqual(result["half_vs_half"],4.)


if __name__ == "__main__":
    unittest.main()
