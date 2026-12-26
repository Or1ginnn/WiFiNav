"""Checks for isolating motion, RSSI, phase, map and oracle inputs."""
import unittest
import numpy as np

from wifinav_ap_phase_pilot import expected, locate
from wifinav_motion_rssi import NAMES, objective, pool, solve
from wifinav_motion_stress import observe


class Motion(unittest.TestCase):
    def setUp(self):
        self.arc = np.arange(24)*.1
        self.xy = np.column_stack([np.cos(self.arc), np.sin(self.arc)])
        self.yaw = self.arc.copy()
        self.db = -59.-8*np.sin(self.arc)
        self.truth = np.array([[3., -2.]])
        self.z = np.exp(1j*expected(self.xy, self.yaw, self.truth)[0])

    def test_same_frozen_phase_locator(self):
        estimate = solve(self.xy, self.yaw, self.z, self.arc, self.db)
        baseline = locate(self.xy, self.yaw, self.z[:, None], half=60.)[1]
        np.testing.assert_allclose(estimate[0], baseline)
        self.assertLess(np.linalg.norm(estimate[NAMES.index('joint')]-self.truth[0]), .25)

    def test_power_uses_linear_mean(self):
        pos, db, w = pool(np.zeros((3, 2)), np.array([0., .1, .3]), np.array([-50., -70., -90.]))
        self.assertEqual(len(pos), 2)
        self.assertAlmostEqual(db[0], -50.+10*np.log10(.505))
        self.assertAlmostEqual(w.sum(), 1.)
        self.assertGreater(w[0], w[-1])
        self.assertGreater(w[-1], 0.)
        with self.assertRaises(ValueError):
            pool(self.xy, self.arc[::-1], self.db)

    def test_no_bounds_leakage(self):
        a = solve(self.xy, self.yaw, self.z, self.arc, self.db)
        b = solve(self.xy, self.yaw, self.z, self.arc, self.db, np.array([[-1., -1.], [1., 1.]]))
        np.testing.assert_allclose(a, b[:len(a)])
        self.assertTrue(np.all(abs(b[len(a):]) <= 1.3000001))

    def test_power_isolation_and_saturation(self):
        def scores(db):
            return objective(np.array([[3., -2.], [60., 0.]]), self.xy, self.yaw,
                             self.z, pool(self.xy, self.arc, db))
        a = scores(self.db)
        b = scores(self.db+8.)
        for key in ('phase', 'reweight', 'narrow_prior', 'narrow_rssi'):
            np.testing.assert_allclose(a[:, NAMES.index(key)], b[:, NAMES.index(key)])
        self.assertGreater(a[1, NAMES.index('joint')], b[1, NAMES.index('joint')])

    def test_prefix_causality_and_hidden_truth(self):
        q = dict(xy=self.xy, yaw=self.yaw, s=self.arc, rssi=self.db[:, None],
                 phase=np.stack([self.z, self.z], axis=-1)[:, None],
                 bounds=np.array([[-5., -5.], [5., 5.]]))
        m = np.arange(len(self.xy)) < 12
        a = observe(q, 0, m, 0, 0)
        q.update(truth=np.array([[300., 50.]]), powers=np.array([-99.]))
        for key in ('xy', 'yaw', 's', 'phase', 'rssi'):
            q[key][~m] = np.nan
        np.testing.assert_array_equal(a, observe(q, 0, m, 0, 0))


if __name__ == '__main__':
    unittest.main()
