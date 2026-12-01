import unittest
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_objectnav_ap_receiver import FREQUENCIES, WAVELENGTH
from objectnav_receiver_v2 import localize, unique_rays


class ReceiverTests(unittest.TestCase):
    def test_consolidates_coincident_reflections_and_keeps_separate_paths(self):
        types = np.array([[0, 1, 1, 1, 3], [0, 0, 0, 0, 0]])
        vertices = np.zeros((2, 5, 3))
        vertices[0, :, 0] = [0., 1., 1.0005, 1.002, 1.]
        keep = unique_rays(types, vertices, np.array([1., 3., 2., 4., 5.]),
                           np.array([False, True, True, True, False]))
        self.assertEqual(keep.tolist(), [True, False, True, True, True])

    def test_localizes_agreeing_packets_and_withholds_stationary_ones(self):
        positions = np.array([[0., 0.], [0., 2.], [0., 4.], [3., 4.], [5., 1.]])
        points = np.tile(np.array([[-1., -1.], [-1., 1.], [1., -1.], [1., 1.]]) * WAVELENGTH / 4.,
                         (len(positions), 1, 1))
        target = np.array([2., 2.])
        carrier = np.exp(-2j * np.pi * 80e-9 * FREQUENCIES)
        packets = []
        for pos, antenna in zip(positions, points):
            delta = target - pos
            planar = delta / np.sqrt(np.dot(delta, delta) + 1.)
            array = np.exp(2j * np.pi / WAVELENGTH * (antenna @ planar))
            packets.append((-50., array[:, None] * carrier))
        bounds = (np.array([-5., -5.]), np.array([8., 8.]))
        estimate, receipt = localize(positions, points, packets, bounds)
        self.assertEqual(receipt["status"], "estimated")
        self.assertLess(np.linalg.norm(np.asarray(estimate) - target), .15)
        position = np.repeat(positions[:1], len(positions), axis=0)
        estimate, receipt = localize(position, points, [packets[0]] * len(packets), bounds)
        self.assertIsNone(estimate)
        self.assertEqual(receipt["status"], "low_confidence")
