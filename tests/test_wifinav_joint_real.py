import unittest

import numpy as np
import shapely

from wifinav_joint_real import FREQ, describe, fixed_gain, halves, slab, spatial, wall_hits


class JointRealTests(unittest.TestCase):
    def test_reference_replay_splits_time_and_never_uses_missing_sentinel(self):
        samples = np.array([[-80., -100.], [-74., -100.], [-100., -61.], [-71., -63.]])
        a, b = halves([samples])[:, 0]
        self.assertEqual(a[0], -77.)
        self.assertTrue(np.isnan(a[1]))
        np.testing.assert_array_equal(b, [-71., -62.])
        with self.assertRaises(ValueError):
            halves([samples[:1]])

    def test_borderline_weak_definition_and_common_support(self):
        actual = np.array([-75., -80., -70., -81., -92., np.nan])
        pred = np.array([-76., -75., -70., -79., np.nan, -50.])
        stats = describe(actual, pred)
        self.assertEqual(stats['near'], dict(n=3, flips=2))
        self.assertEqual(stats['far'], dict(n=1, flips=0))
        self.assertEqual(stats['weak']['positive'], 2)
        self.assertEqual(stats['weak']['hit'], 1)
        self.assertEqual(stats['weak']['n'], 4)

    def test_fixed_geometry_with_and_without_two_walls(self):
        room = shapely.box(1., -2., 3., 2.)
        query = np.array([[-4., 0.], [4., 0.]])
        reported = fixed_gain(np.array([0., 0.]), query, room)
        fs = -20 * np.log10(4 * np.pi * FREQ * np.sqrt(17.) / 299792458.)
        np.testing.assert_allclose(reported, [fs, fs - 2 * slab()[0]], atol=1.e-9)

    def test_wall_double_face_across_probe_segments(self):
        walls = [(np.array([x, -2.]), np.array([x, 2.])) for x in (.99, 1.01, 2.)]
        d, prev = np.zeros(1), np.array([-np.inf])
        a, b, c = [np.array([[x, 0., 1.]]) for x in (0., 1., 3.)]
        self.assertEqual(wall_hits(a, b, walls, d, prev)[0], 1)
        self.assertEqual(wall_hits(b, c, walls, d, prev)[0], 1)
        self.assertEqual(d[0], 3.)

    def test_timerange_independent_reference_weighting(self):
        xy = np.array([[0., 0.], [4., 0.], [1., 0.]])
        refs = np.array([[0., 0.], [2., 0.]])
        np.testing.assert_allclose(spatial(xy, refs, np.array([4., 8.])), [4., 8., 6.])


if __name__ == '__main__':
    unittest.main()
