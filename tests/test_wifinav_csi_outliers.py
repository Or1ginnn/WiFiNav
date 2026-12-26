"""Checks for the two-route diagnostic, including the shared early-peak lag."""
import unittest

import numpy as np

from wifinav_csi_outliers import BINS, RADIO, evidence, expected, histories, peak_offset


class Outliers(unittest.TestCase):
    def test_shared_peak_with_circular_wrap(self):
        step = .25 / RADIO['bandwidth_hz']
        grid = 4 * RADIO['fft_size']
        delay = np.array([2., 9., grid+4]) * step
        hz = BINS * RADIO['bandwidth_hz'] / RADIO['fft_size']
        h = np.exp(-2j*np.pi*delay[:, None]*hz)
        h = np.stack([h, h*np.exp(.7j)], axis=1)
        nominal = np.array([2., 1., grid-1])*step
        np.testing.assert_allclose(peak_offset(h, nominal), [0., 25., 15.625], atol=1e-6)

    def test_score_decomposition(self):
        xy = np.array([[1., 2.], [1., 3.], [0., 4.]])
        yaw = np.array([0., 0., np.pi/4])
        truth = np.array([3., 3.])
        candidate = np.array([-4., 1.])
        observed = np.exp(1j*expected(xy, yaw, truth[None])[0])
        diff, err, pair = evidence(xy, yaw, observed, truth, candidate)
        self.assertLess(diff.mean(), 0.)
        np.testing.assert_allclose(err, 0., atol=1e-6)
        self.assertAlmostEqual(pair[1]-pair[0], diff.mean())

    def test_first_group_order(self):
        t = np.array([[1., 0., 1e-8, .2, .4], [2., 0., 2e-8, .1, .4]])
        table = dict(offsets=np.array([0, 2]), taps=t)
        runs = [[[(t[1], None, bytes([8, 4]), None)]],
                [[(t[1], None, bytes([1]), None)]]]
        self.assertEqual(histories(runs, table, 0), [b'', bytes([8, 4])])
        with self.assertRaises(KeyError):
            histories([], table, 0)


if __name__ == '__main__':
    unittest.main()
