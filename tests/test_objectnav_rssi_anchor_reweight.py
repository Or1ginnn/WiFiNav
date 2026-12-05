"""Regress RSSI weighting and empty-frame semantics for frozen replays."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_objectnav_rssi_anchor_reweight import reweight, weighted_median
from audit_objectnav_vlfm_maps import snapshot


class FakeMapper:
    _map = np.zeros((3, 3), dtype=bool)
    explored_area = np.zeros((3, 3), dtype=bool)
    pixels_per_meter = 1.

    def _px_to_xy(self, points):
        return points.astype(float)


class RSSIReweightTest(unittest.TestCase):
    def test_aligned_measurement_receives_larger_weight(self):
        class Clear:
            def trace(self, sources, receivers):
                shape = (len(sources), len(receivers))
                return np.zeros(shape, dtype=int), np.zeros(shape)

        weights, rssi, *_ = reweight(Clear(), np.array([0., 0.]), 1., np.array([[3., 0.]]),
                                     np.array([[2., 0.], [3., 1.]]), np.array([-78., -52.]))
        self.assertGreater(weights[0, 0], weights[0, 1])
        self.assertEqual(weighted_median(rssi[0], weights[0]), rssi[0, 0])

    def test_empty_snapshot_has_only_unknown_cells(self):
        mapper, seen = FakeMapper(), np.zeros((3, 3), dtype=np.uint8)
        with self.assertRaises(ValueError):
            snapshot(mapper, seen, [0., 0.], 0.)
        export = snapshot(mapper, seen, [0., 0.], 0., allow_empty=True)
        self.assertEqual(export["shape"], [1, 1])
        self.assertEqual(export["state_b64"], "AA==")
        self.assertEqual((export["known_free"], export["known_obstacle"]), (0, 0))
