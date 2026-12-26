import unittest
import numpy as np

from wifinav_hwild import center, contrast, stats


class ChainContrastTests(unittest.TestCase):
    def test_power_first_and_pair_order(self):
        h = np.array([[[0., 2.], [1., 1.], [2., 2.]]], complex)
        np.testing.assert_allclose(contrast(h), 10*np.log10([[2., .5, .25]]))

    def test_common_gain_and_phase_cancel(self):
        h = np.array([[[1., 3.], [1j, .1]], [[1., 2j], [1., 4.]]])
        np.testing.assert_allclose(contrast(h), contrast(h*np.array([.7j, 3.])[:, None, None]))

    def test_no_filling_missing_chains(self):
        for h in [np.zeros((2, 2, 3), complex), np.ones((1, 1, 2), complex),
                  np.full((1, 3, 2), np.nan+0j), np.ones((2, 2, 2))]:
            with self.assertRaises(ValueError):
                contrast(h)

    def test_remove_pairwise_medians_only_for_description(self):
        x = np.array([[4., -10.], [5., -9.], [6., 0.]])
        np.testing.assert_array_equal(center(x), [[-1., -1.], [0., 0.], [1., 9.]])
        self.assertEqual(stats(center(x))['n'], 6)
