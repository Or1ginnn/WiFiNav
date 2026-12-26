import unittest

import numpy as np

from wifinav_stage1_alignment import phase_delta


class AlignmentTest(unittest.TestCase):
    def test_common_positive_gain_and_undefined_cross(self):
        h = np.ones((3, 2, 1, 4), complex)
        h[:, 1] *= 1j
        h[2, 1, 0, 2:] *= -1
        out = phase_delta(h, h * np.array([.01, 100., 1.])[:, None, None, None])
        np.testing.assert_allclose(out, [0., 0.], atol=1e-12)

    def test_principal_angle(self):
        h = np.ones((2, 2, 1, 4), complex)
        g = h.copy()
        h[0, 1] *= np.exp(1j*np.deg2rad(179.))
        g[0, 1] *= np.exp(1j*np.deg2rad(-179.))
        g[1, 1] *= -1
        np.testing.assert_allclose(phase_delta(h, g), [2., 180.], atol=1e-12)

    def test_reject_bad_shape_or_nan(self):
        h = np.ones((1, 2, 1, 4), complex)
        with self.assertRaises(ValueError):
            phase_delta(h[:, :1], h)
        h[0, 0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            phase_delta(h, h)
