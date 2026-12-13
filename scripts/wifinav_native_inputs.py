"""Read-only radio features in VLFM's reset-frame coordinates, in metres."""
import gzip
import json

import numpy as np


def map_axes(view):
    """Origin and XY-to-pixel transform for both model input paths."""
    if "first_center_xy" in view:
        origin = np.asarray(view["first_center_xy"])
        axes = np.asarray([view["column_step_xy"], view["row_step_xy"]])
    else:
        # Older snapshots use synthetic XZ = (-left, -forward).
        origin = -np.asarray(view["first_center_xz"])[::-1]
        axes = -np.asarray([view["column_step_xz"], view["row_step_xz"]])[:,::-1]
    return origin, np.linalg.inv(axes)


def native_frames(folder):
    """Yield the current VLFM view and only its causal radio history. No labels or actions."""
    with np.load(folder/"history.npz") as packet:
        poses, received, rssi = packet["pose"], packet["received"], packet["rssi"]
    if len(poses) != len(rssi) or not np.array_equal(received, np.isfinite(rssi)):
        raise ValueError("Invalid packet timeline")
    history = []
    with gzip.open(folder/"robot.maps.gz","rt") as stream:
        for line in stream:
            step, xy, view = json.loads(line)
            if ("first_center_xy" not in view or not len(history) <= step < len(poses)
                    or not np.allclose([*xy,view["heading"]],poses[step],atol=1e-6,rtol=0)):
                raise ValueError("Expected a synchronized native VLFM frame")
            for t in range(len(history),step+1):
                history.append((t, tuple(poses[t,:2]), float(rssi[t]) if received[t] else None))
            yield step, xy, view, tuple(history)
