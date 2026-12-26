import unittest

import numpy as np

from wifinav_spectral_pilot import BINS, GROUPS, delay_ns, spectral


class PilotSpectralTest(unittest.TestCase):
    def test_groups_and_gain(self):
        self.assertEqual([len(g) for g in GROUPS.values()], [242, 54, 28])
        self.assertTrue(np.all(np.isin(GROUPS['common28'], BINS)))
        h = np.exp(1j*BINS)*np.where(BINS > 0, 10., 1.)
        np.testing.assert_allclose(spectral(h, BINS), 10.)
        np.testing.assert_allclose(spectral(h*.03, BINS), spectral(h, BINS))
        with self.assertRaises(ValueError):
            spectral(h, BINS[::-1])

    def test_ap_major_and_weighting(self):
        # AP 0 has one and two paths, AP 1 has one and three.
        counts = np.array([[1, 1], [2, 3]])
        ptr = np.array([0, 1, 3, 4, 7])
        taps = np.zeros((7, 5))
        taps[:, 0] = [1, 1, 1, 1, 1, 1, 1]
        taps[2, 1] = np.sqrt(2)
        taps[:, 2] = np.array([2, 1, 5, 2, 1, 4, 7])*1e-9
        np.testing.assert_allclose(delay_ns(taps, ptr, counts),
                                   [[0, 0], [np.sqrt(3), np.sqrt(6)]], atol=1e-12)
        with self.assertRaises(ValueError):
            delay_ns(taps, ptr, counts.T)


if __name__ == '__main__':
    unittest.main()
