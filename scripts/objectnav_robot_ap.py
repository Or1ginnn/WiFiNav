"""AP estimates in a fixed episode frame: x forward at reset, y left, metres."""
import math

import numpy as np

from audit_objectnav_ap_receiver import WAVELENGTH
from objectnav_receiver_v2 import APTrack, fit_planar


def action_odometry(actions, forward_m=.25, turn_degrees=30.):
    x = y = yaw = 0.
    yield (x, y, yaw)
    for action in actions:
        if action == "move_forward":
            x += forward_m * math.cos(yaw)
            y += forward_m * math.sin(yaw)
        elif action == "turn_left":
            yaw += math.radians(turn_degrees)
        elif action == "turn_right":
            yaw -= math.radians(turn_degrees)
        elif action != "stop":
            raise ValueError(f"Unknown action {action!r}")
        yield (x, y, yaw)


def array_offsets(yaw):
    """Antenna order in the CSI packet is signed body right, then forward."""
    forward = np.array([math.cos(yaw), math.sin(yaw)])
    right = np.array([forward[1], -forward[0]])
    return np.array([r * right + f * forward for r in (-1, 1) for f in (-1, 1)]) * WAVELENGTH / 4


class RobotAP:
    def __init__(self):
        self.positions = []
        self.offsets = []
        self.packets = []
        self.track = APTrack()

    def observe(self, local_pose, packet):
        x, y, yaw = local_pose
        self.positions.append((x, y))
        self.offsets.append(array_offsets(yaw))
        self.packets.append(packet)

    def estimate(self, step):
        if not self.positions:
            return {"step": step, "xy_m": None, "status": "unavailable", "views": 0}
        positions = np.array(self.positions)
        bounds = (positions.min(axis=0) - 8., positions.max(axis=0) + 8.)
        fit, evidence = fit_planar(positions, self.offsets, self.packets, bounds)
        # APTrack stores two planar coordinates without transforming them.
        history = self.track.update(step, fit, evidence)
        xy = history["point_xz"]
        if xy is not None:
            status = "confirmed"
        else:
            xy = evidence.get("proposal_xy")
            status = "provisional" if xy is not None else "unavailable"
        return {"step": step, "xy_m": xy, "status": status, "views": evidence["views"]}
