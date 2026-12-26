import unittest

import numpy as np

from wifinav_csi_neighbors import C, hint, neighbor, search


def ray(kind, distance=1., position=0.):
    return (np.array([1., 0., distance/C, 0., 0.]), np.array([0., 0., 1.]),
            bytes([kind]), np.array([[position, 0., 0.]]))


class TestNeighbors(unittest.TestCase):
    def setUp(self):
        self.x = dict(rx=np.array([[0., 0., 0.], [.02, 0., 0.], [.04, 0., 0.]]),
                      route=np.array([0, 0, 1]))

    def test_check_vertex_mode_and_length(self):
        a = ray(8)
        self.assertTrue(hint(a, [ray(8, 1.02, .049)], .02, .05))
        for b in [ray(1), ray(8, 1.022), ray(8, 1., .051)]:
            self.assertFalse(hint(a, [b], .02, .05))

    def test_no_crossing_routes_or_access_points(self):
        a, b = ray(8), ray(1)
        rows = [[a], [a], [a], [b], [b], [b]]
        self.assertTrue(neighbor(a, self.x, rows, 1, [-1], .05))
        for i in [2, 3, 4]:
            self.assertFalse(neighbor(a, self.x, rows, i, [-1], .05))

    def test_matched_in_source_distinct_from_other(self):
        a, b = ray(8), ray(1, 1.2)
        report = search(self.x, [[[a], [a], [a]], [[a], [b], [b]]],
                        np.array([0., 100., 90.]))
        self.assertEqual(report['missing'], 2)
        self.assertEqual(report['positive_last_5cm'], 1)
        self.assertEqual(report['last_5cm'], 1)
        self.assertEqual(report['diffraction_without_reflection_last'], 1)
        self.assertEqual(report['one_reflection_last'], 0)
