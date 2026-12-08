import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_objectnav_robot_ap import basis
from objectnav_robot_ap import action_odometry, array_offsets, RobotAP, WAVELENGTH


class FrameTests(unittest.TestCase):
    def test_local_forward_then_left(self):
        path = list(action_odometry(["move_forward"] + ["turn_left"] * 3 + ["move_forward"]))
        np.testing.assert_allclose(path[-1], [.25, .25, math.pi / 2])
        np.testing.assert_allclose([1., 0.] @ basis(math.pi / 2), [-1., 0.], atol=1e-9)
        np.testing.assert_allclose([0., 1.] @ basis(0), [-1., 0.])
        self.assertIsNone(RobotAP().estimate(0)["xy_m"])

    def test_array_and_estimate_in_forward_left_axes(self):
        ap = np.array([2., -1.5])
        receiver = RobotAP()
        for x, y, yaw in [(0., 0., 0.), (1., 0., .5), (1., 1., 2.), (0., 1., 0.)]:
            # Synthesize in antenna body axes independently of the solver.
            delta = ap - [x, y]
            right = np.dot(delta, [math.sin(yaw), -math.cos(yaw)])
            ahead = np.dot(delta, [math.cos(yaw), math.sin(yaw)])
            phase = np.array([-right-ahead, -right+ahead, right-ahead, right+ahead])
            wave = np.exp(.5j * np.pi * phase / math.sqrt(1. + delta @ delta))
            receiver.observe((x, y, yaw), (-50., np.tile(wave[:, None], (1, 64))))
        self.assertLess(math.dist(receiver.estimate(4)["xy_m"], ap), .15)
        np.testing.assert_allclose(array_offsets(0)[0], [-1., 1.] * np.array(WAVELENGTH/4))
