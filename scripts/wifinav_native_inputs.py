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


def training_targets(folder):
    """Offline label and loss weight by (step, frontier). Never an observation feature."""
    labels = {(s,j): v for s,j,reason,v,_ in json.loads((folder/"labels.json").read_bytes())
              if reason == "usable"}
    rows = json.loads((folder/"weights.json").read_bytes())
    factors = {(s,j): w for s,j,w in rows}
    if (len(rows) != len(factors) or factors.keys() != labels.keys()
            or any(not 0 < w <= 1 for w in factors.values()) or not np.isfinite(list(labels.values())).all()):
        raise ValueError("Unaligned training weights")
    return {k: (v, factors[k]) for k,v in labels.items()}


def csi_prefix(folder, through):
    """Only first visits in the robot's local 25 cm grid, up to the observation cutoff."""
    with np.load(folder/"history.npz") as packet:
        poses, received, rssi, csi = (packet[k] for k in ("pose","received","rssi","csi"))
    if not 0 <= through < len(poses):
        raise ValueError("Invalid observation cutoff")
    visited = set()
    for i, pose in enumerate(poses[:through+1]):
        cell = tuple(np.floor(pose[:2]/.25).astype(int))
        if cell in visited:
            continue
        visited.add(cell)
        yield i, pose, ((float(rssi[i]), csi[i]) if received[i] else None)
