"""Coverage, causality and geometry tests for the virtual-source pilot."""
import unittest

import numpy as np

from wifinav_csi_continuity import C, gate, visible


class ContinuityTests(unittest.TestCase):
    def test_virtual_source_and_matching(self):
        old = np.array([[6., 1., 0.]])
        delta = np.array([.02, 0., 0.])
        current = np.vstack([old-delta, old-delta+[.00025, 0., 0.]])
        np.testing.assert_array_equal(visible(old, current, delta), [True, False])
        self.assertFalse(visible(old, old, delta)[0])
        u = np.array([[-1., 0., 0.]])*np.linalg.norm(current[0])
        self.assertFalse(visible(old, u, delta)[0])
        self.assertFalse(visible(old[:0], current, delta).any())

    def setUp(self):
        self.rx = np.array([[0., 0., 0.], [.02, 0., 0.], [.04, 0., 0.]])
        self.route = np.array([0, 0, 1])
        self.taps = np.array([[3., 4., (d-x)/C, np.pi/2, 0.]
                              for _ in (0, 1) for x in self.rx[:, 0] for d in (1., 2., 8.)])
        self.ptr = np.arange(0, 19, 3)
        self.support = np.tile([1., .5, .5], 6)

    def test_separate_earliest_and_late(self):
        obs = self.taps.copy()
        gain, late, trusted = gate(self.rx, self.route, obs, self.ptr, self.support)
        np.testing.assert_array_equal(np.flatnonzero(late), [2, 5, 8, 11, 14, 17])
        np.testing.assert_array_equal(np.flatnonzero(trusted), [5, 14])
        np.testing.assert_allclose(gain[:9], [1., 1/6, 1/6, 1., 1/6, .5, 1., 1/6, 1/6])
        np.testing.assert_allclose(gain[:9], gain[9:])
        np.testing.assert_array_equal(obs, self.taps)

    def test_no_future_and_no_cross_ap(self):
        gain = gate(self.rx, self.route, self.taps, self.ptr, self.support)[0]
        self.taps[5, 2] += .002/C
        changed = gate(self.rx, self.route, self.taps, self.ptr, self.support)[0]
        np.testing.assert_array_equal(np.flatnonzero(gain != changed), [5])

    def test_reject_malformed_table(self):
        with self.assertRaises(ValueError):
            gate(self.rx, self.route, self.taps, self.ptr[:-1], self.support)
        self.support[0] = .25
        with self.assertRaises(ValueError):
            gate(self.rx, self.route, self.taps, self.ptr, self.support)


if __name__ == '__main__':
    unittest.main()
