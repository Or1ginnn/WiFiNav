import base64
import unittest

import numpy as np

from wifinav_native_ap20 import checkpoints, check_pose
from wifinav_score_native_ap20 import map_cell, packets


class NativeReplayTest(unittest.TestCase):
    def test_final_is_scored_once(self):
        self.assertEqual(checkpoints(25), [25])
        self.assertEqual(checkpoints(41), [25, 41])
        self.assertEqual(checkpoints(177), [25, 50, 177])

    def test_reset_forward_left_and_compass(self):
        self.assertEqual(check_pose([3., -2., .5], 2., -3., .5), 0.)
        with self.assertRaises(ValueError):
            check_pose([3., 2., .5], 2., -3., .5)
        with self.assertRaises(ValueError):
            check_pose([3., -2., .5], 2., -3., -.5)

    def test_packet_allowlist_and_prefix(self):
        packet = np.ones((4, 64), dtype="<c8")
        record = {"csi_base64": base64.b64encode(packet).decode(),
                  "samples": [{"step": 0, "received": False},
                              {"step": 5, "received": True, "csi_index": 0, "position_xyz": None,
                               "yaw_deg": 45., "rssi_dbm": -70.}]}
        observed = packets(record, 5)
        self.assertIsNone(observed[0])
        self.assertEqual(len(observed[5]), 2)
        np.testing.assert_array_equal(observed[5][1], packet)
        with self.assertRaises(ValueError):
            packets(record, 4)
        record["samples"].append(record["samples"][-1])
        with self.assertRaises(ValueError):
            packets(record, 5)

    def test_native_map_does_not_clip_ap(self):
        view = dict(column_step_xy=[0., -.05], row_step_xy=[.05, 0.], first_center_xy=[0., 0.],
                    shape=[2, 2], state_b64=base64.b64encode(bytes([0, 1, 2, 1])).decode())
        self.assertEqual(map_cell(view, [.05, 0.]), "obstacle")
        self.assertEqual(map_cell(view, [0., -.05]), "free")
        self.assertEqual(map_cell(view, [0., 0.]), "unknown")
        self.assertEqual(map_cell(view, [-.5, .4]), "outside_crop")
        self.assertIsNone(map_cell(view, None))
