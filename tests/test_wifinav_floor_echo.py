"""Geometry-only unit tests. No ray-tracing runtime needed."""
import unittest

import numpy as np

from wifinav_floor_echo import C, FC, echo, level


class FloorEcho(unittest.TestCase):
    def test_planar_image_and_arrival(self):
        tx = np.array([[0., 0., 1.6], [0., 0., 1.6]])
        rx = np.array([[2.2, 0., .6], [0., -2.2, .6]])
        p, taps = echo(tx, rx, 0.)
        np.testing.assert_allclose(p, [[1.6, 0., 0.], [0., -1.6, 0.]])
        np.testing.assert_allclose(taps[:, 2]*C, 2.2*np.sqrt(2))
        np.testing.assert_allclose(taps[:, 3], 3*np.pi/4)
        np.testing.assert_allclose(np.exp(1j*taps[:, 4]), [-1, 1j], atol=1e-13)
        gain = np.linalg.norm(taps[:, :2], axis=1)
        self.assertTrue((gain > 0).all())
        self.assertTrue((gain < C/(4*np.pi*FC*2.2*np.sqrt(2))).all())
        np.testing.assert_allclose(taps[0, :2], taps[1, :2])

    def test_reflection_is_reciprocal_and_translation_invariant(self):
        tx = np.array([[2., 3., 1.6]])
        rx = np.array([[4., 6., .6]])
        p, fwd = echo(tx, rx, 0.)
        offset = np.array([.2, -.7, -2.1])
        q, rev = echo(rx+offset, tx+offset, offset[2])
        np.testing.assert_allclose(p+offset, q)
        np.testing.assert_allclose(fwd[:, :3], rev[:, :3])

    def test_height_is_area_weighted_and_local(self):
        tri = np.array([[0.,0.,0.], [1.,0.,0.], [0.,1.,0.]])
        t = [tri, tri*20+[0,0,3.], tri[:, [2,0,1]]]
        t += [tri*.01+[0,0,.02]]*100
        self.assertEqual(level(t, .01), 0.)
        self.assertEqual(level(t, 3.), 3.)
        with self.assertRaises(ValueError):
            level(t, 5.)
        with self.assertRaises(ValueError):
            echo(tri, tri, 0.)
