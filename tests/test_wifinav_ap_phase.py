"""Deterministic probes of baseline polarity, array ambiguities and pose alignment."""
import unittest

import numpy as np

from wifinav_ap_phase_pilot import BINS, C, RADIO, expected, locate, phases
from wifinav_ap_phase_turn import samples
from wifinav_ap_phase_eval import summarize
from wifinav_ap_phase_power import blocks, fit


class PhaseTest(unittest.TestCase):
    def test_propagation_sign_and_unknown_common_phase(self):
        f = RADIO['center_hz'] + BINS * 312500.
        # Direct wave from (3, 0, 1), actual spherical path lengths to the two elements.
        r = np.sqrt((3.-np.array([-.0135, .0135]))**2+1.)
        h = np.exp(-2j*np.pi*r[:, None]*f/C)
        delay = np.exp(-2j*np.pi*BINS*16/1024.)
        z = phases(np.stack((h, h*delay*4*np.exp(.7j))))
        want = np.exp(1j*expected(np.zeros((1, 2)), np.zeros(1), np.array([[3., 0.]]))[0, 0])
        np.testing.assert_allclose(z[0], want, atol=2e-5)
        np.testing.assert_allclose(z[1], z[0], atol=1e-10)
        np.testing.assert_allclose(phases(h[None, ::-1]), z[:1].conj(), atol=1e-10)

    def test_early_peak_rejects_late_strong_reflection(self):
        echo = 1.7*np.exp(-2j*np.pi*BINS*20/1024.)
        h = np.stack([1+echo, 1+1j*echo])
        wide, early = phases(h[None])[0]
        self.assertGreater(np.angle(wide), .7)
        self.assertLess(abs(np.angle(early)), .1)

    def test_no_signal(self):
        with self.assertRaises(ValueError):
            phases(np.zeros((1, 2, len(BINS)), complex))

    def test_clean_joint_fit_and_unknown_power(self):
        xy = np.array([[-2., 0.], [0., 2.], [2., 0.], [0., -2.]])
        yaw = np.arange(4)*np.pi/2
        truth = np.array([1.2, 2.4])
        phi = expected(xy, yaw, truth[None]).ravel()
        distance = np.sqrt(1.+np.sum((xy-truth)**2, axis=1))
        h = np.exp(1j*phi[:, None, None]*np.array([-.5, .5])[None, :, None] *
                   (1.+BINS*312500./RADIO['center_hz']))/distance[:, None, None]
        arc = np.arange(4)
        est = fit(xy, yaw, h, arc)
        np.testing.assert_allclose(est, np.tile(truth, (3, 1)), atol=1e-8)
        np.testing.assert_allclose(est, fit(xy, yaw, 2j*h, arc), atol=1e-8)

    def test_block_averaging_in_linear_power(self):
        xy = np.array([[0., 0.], [.10, 0.], [.20, 0.]])
        h = np.array([1., 3., 1.])[:, None, None]
        centers, values = blocks(xy, h, xy[:, 0])
        np.testing.assert_allclose(centers, [[.05, 0.], [.20, 0.]])
        np.testing.assert_allclose(values, [5*np.log10(5), -5*np.log10(5)])

    def test_static_mirror_and_rotation(self):
        pts = np.array([[2., 1.], [2., -1.]])
        ph = expected(np.zeros((2, 2)), np.array([0., np.pi/2]), pts)
        self.assertAlmostEqual(ph[0, 0], ph[1, 0])
        self.assertAlmostEqual(ph[0, 1], -ph[1, 1])
        self.assertGreater(ph[0, 1], .5)

    def test_localization_and_no_seed_mixing(self):
        xy = np.array([[-2., 0.], [0., 2.], [2., 0.], [0., -2.]])
        yaw = np.arange(4)*np.pi/2
        truth = np.array([1.2, 2.4])
        obs = np.exp(1j*expected(xy, yaw, truth[None]).T)
        est = locate(xy, yaw, obs)
        np.testing.assert_allclose(est, np.tile(truth, (2, 1)), atol=1e-8)
        other = np.exp(1j*np.arange(4))
        both = locate(xy, yaw, np.column_stack((obs, other)))
        np.testing.assert_array_equal(est, both[:2])
        np.testing.assert_array_equal(locate(xy, yaw, other[:, None]), both[2:])

    def test_samples_and_task_weighting(self):
        self.assertEqual(len(set(samples(57, 10))), 10)
        with self.assertRaises(ValueError):
            samples(4, 5)
        a = dict(links=10, outside=0, on_edge=[0]*4)
        r = summarize([dict(a, error_m=[[5., 2., 2., 1.], [5., 3., 3., 2.]]),
                       dict(a, error_m=[[1., 2., 2., 3.]])])['methods']['early_robust']
        self.assertEqual((r['improved'], r['worse'], r['tasks_improved']), (2, 1, 1))
        self.assertEqual(r['task_median_m'], 2.25)


if __name__ == '__main__':
    unittest.main()
