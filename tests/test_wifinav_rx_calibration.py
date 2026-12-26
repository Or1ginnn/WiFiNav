import unittest
import numpy as np
from wifinav_ax210_bench import anchor_test, continuity
from wifinav_rx_calibration import (Layout, fit_reference, relative, rotate,
                                    simulate_reference_noise)


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.layout = Layout('boot-a', 5220000000, 20000000, (-2, -1, 1, 2))
        self.cable = np.array([.01, .02, .01, -.01])
        self.bias = np.array([-3.14, 3.13, .33, 2.5])
        self.h = np.ones((64, 2, 4), complex)*np.exp(1j*np.arange(64)[:, None, None])
        self.ref = rotate(self.h, np.exp(1j*(self.bias+self.cable)))
        self.ref[::2, 1] *= np.exp(.03j)
        self.ref[1::2, 1] *= np.exp(-.03j)
        self.p = fit_reference(self.ref, self.layout, known_phase_rad=self.cable)

    def test_known_fixture_and_phase_wrap(self):
        self.assertTrue(self.p.stable())
        np.testing.assert_allclose(self.p.response, np.exp(1j*self.bias))
        channel = rotate(self.h, np.exp(1j*np.arange(4)))
        raw = self.p.apply(channel, self.layout, simulate=True)
        np.testing.assert_allclose(self.p.apply(raw, self.layout), channel)
        np.testing.assert_allclose(abs(raw), abs(channel))

    def test_no_transfer(self):
        for layout in (Layout('boot-b', 5220000000, 20000000, (-2, -1, 1, 2)),
                       Layout('boot-a', 5210000000, 80000000, (-2, -1, 1, 2)),
                       Layout('boot-a', 5220000000, 20000000, (-1, -2, 1, 2))):
            with self.assertRaises(ValueError):
                self.p.apply(self.h, layout)
        with self.assertRaises(ValueError):
            relative(self.h[:, :1], self.layout)

    def test_canceling_modes_and_missing_bins(self):
        self.ref[::2, 1] *= -1
        p = fit_reference(self.ref, self.layout, known_phase_rad=self.cable)
        self.assertFalse(p.stable())
        self.assertGreater(min(p.r2), .99)
        with self.assertRaises(ValueError):
            p.apply(self.h, self.layout)
        self.ref[:, 1, 0] = 0
        with self.assertRaises(ValueError):
            fit_reference(self.ref, self.layout, known_phase_rad=self.cable)

    def test_empirical_phase_only(self):
        ref = rotate(self.ref, np.exp(-1j*self.cable))
        raw = simulate_reference_noise(self.h, self.layout, self.p, ref, np.random.default_rng(3))
        np.testing.assert_allclose(abs(raw), abs(self.h))
        z = relative(self.p.apply(raw, self.layout), self.layout)
        np.testing.assert_allclose(abs(np.angle(z)), .03)
        np.testing.assert_allclose(z, np.repeat(z[:, :1], 4, axis=1))
        state = np.repeat([1, -1], 32)
        alt = simulate_reference_noise(self.h, self.layout, self.p, ref, np.random.default_rng(3),
                                       polarity=state)
        np.testing.assert_allclose(alt[:, 1], raw[:, 1]*state[:, None])
        with self.assertRaises(ValueError):
            simulate_reference_noise(self.h, self.layout, self.p, ref, np.random.default_rng(3),
                                     polarity=[0]*64)

    def test_unknown_first_state_and_gap(self):
        z = np.ones((70, 4), complex)
        z[:42] *= -1
        t = np.arange(len(z))*2000000
        s, flips = continuity(z, t)
        self.assertEqual(flips, 1)
        corrected = z*s[:, None]
        np.testing.assert_allclose(corrected, -1.)
        result = anchor_test([dict(z=z, tone=z, ns=t, tracked=corrected)])
        self.assertEqual(result['scored'], 38)
        self.assertEqual(result['over90'], 0)
        t[50:] += 10000000
        s, _ = continuity(z, t)
        self.assertEqual(s[50], 1)
        self.assertEqual(anchor_test([dict(z=z, tone=z, ns=t, tracked=z*s[:, None])])['scored'], 18)

    def test_slow_angle_does_not_trigger(self):
        z = np.exp(1j*np.arange(64)[:, None]/10)*np.ones((64, 4))
        self.assertEqual(continuity(z, np.arange(64)*2000000)[1], 0)
        with self.assertRaises(ValueError):
            continuity(z, np.zeros(64))
