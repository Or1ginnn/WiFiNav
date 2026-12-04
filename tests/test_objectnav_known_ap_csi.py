"""Regression checks for causal CSI scoring and distinguishable virtual-source bearings."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from audit_objectnav_ap_receiver import TX_DBM
from objectnav_known_ap_csi import METHODS, PacketHistory, bearing, predict, triangulate


class ClearMap:
    def trace(self, sources, receivers):
        return np.zeros((len(sources), len(receivers))), np.zeros((len(sources), len(receivers)))


def packet_input(channel):
    samples = [{"received": True, "step": i * 2, "position_xyz": [i * .5, 0., .2 * (i % 2)],
                "yaw_deg": i * 15., "csi_index": i,
                "rssi_dbm": TX_DBM + 10 * np.log10(np.mean(np.abs(matrix)**2))}
               for i, matrix in enumerate(channel)]
    return PacketHistory(samples, channel)


class KnownAPCSITest(unittest.TestCase):
    def test_future_packets_do_not_change_predictions(self):
        rng = np.random.default_rng(23)
        csi = (rng.normal(size=(7, 4, 64)) + 1j * rng.normal(size=(7, 4, 64))) * 1e-4
        variants = (packet_input(csi[:4]), packet_input(csi))
        results = [predict(h, 6, np.array([0., -1.]), 1., np.array([[2.3, 4.]]), ClearMap())
                   for h in variants]
        self.assertEqual([row["packets"] for row in results], [4, 4])
        for method in METHODS:
            np.testing.assert_allclose(results[0][method], results[1][method])

    def test_virtual_bearings_recover_one_reflector_in_clear_geometry(self):
        points = np.array([[0., 0.], [1., 0.], [2., 0.], [3., 1.], [4., -.5]])
        reflector = np.array([1.5, 4.])
        estimate, filtered = triangulate(points, bearing(reflector - points), np.array([1., -1.]))
        np.testing.assert_allclose(estimate, reflector, atol=1e-12)
        np.testing.assert_allclose(filtered, reflector, atol=1e-12)

    def test_phase_alignment_does_not_need_absolute_packet_phase(self):
        rng = np.random.default_rng(34)
        csi = (rng.normal(size=(6, 4, 64)) + 1j * rng.normal(size=(6, 4, 64))) * 1e-4
        phase = np.exp(1j * rng.normal(size=(6, 1, 64)))
        results = [predict(packet_input(channel), 10, np.array([0., -1.]), 1.,
                           np.array([[2., 3.], [.5, 1.]]), ClearMap()) for channel in (csi, csi * phase)]
        for method in METHODS:
            np.testing.assert_allclose(results[0][method], results[1][method], atol=1e-8)

    def test_no_packets_use_common_explicit_fallback(self):
        history = packet_input(np.empty((0, 4, 64), dtype=complex))
        result = predict(history, 0, np.array([0., 0.]), 1., np.array([[2., 1.]]), ClearMap())
        self.assertFalse(result["field_fitted"])
        self.assertEqual(result["packets"], 0)
        for method in METHODS:
            np.testing.assert_equal(result[method], result["free_space"])
