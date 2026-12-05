"""Check bounded RSSI borrowing and keep oracle wall evidence out of the prediction."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_objectnav_rssi_anchor_failures import prefix_details
from audit_objectnav_rssi_anchor_proxy import supported_downward


class ClearMap:
    def trace(self, source, receivers):
        shape = (len(source), len(receivers))
        return np.zeros(shape, dtype=int), np.zeros(shape)


class RSSIAnchorAuditTest(unittest.TestCase):
    def test_supported_nearest_only_lowers_signal(self):
        case = {"distance_dbm": -65., "nearest_dbm": -80., "nearest_m": 2.5,
                "nearest_bridge_hits": 0, "nearest_bridge_unknown_m": .65}
        self.assertEqual(supported_downward(case), -80.)
        self.assertEqual(supported_downward({**case, "nearest_dbm": -60.}), -65.)
        self.assertEqual(supported_downward({**case, "nearest_bridge_unknown_m": .66}), -65.)
        self.assertEqual(supported_downward({**case, "nearest_bridge_hits": 1}), -65.)

    def test_oracle_crossings_only_change_the_diagnosis(self):
        args = (ClearMap(), np.array([0., 0.]), 1., np.array([[2., 1.]]),
                np.array([[1.5, .9], [3., 1.5]]), np.array([-80., -58.]))
        clear, = prefix_details(*args, np.array([0]), np.array([0, 0]))
        blocked, = prefix_details(*args, np.array([2]), np.array([0, 0]))
        for key in ("history", "local_map", "unknown_guard", "supported_downward"):
            self.assertEqual(clear[key], blocked[key])
        self.assertEqual(clear["less_blocked_history_weight"], 0.)
        self.assertAlmostEqual(blocked["less_blocked_history_weight"], 1.)
        self.assertEqual(blocked["same_crossing_count_anchors"], 0)
