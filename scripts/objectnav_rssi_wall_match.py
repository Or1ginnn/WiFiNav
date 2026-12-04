"""Offline point RSSI estimates from causal history and observed ray geometry."""

import numpy as np

MIN_ANCHORS = 2
WALL_DB = 8.0
REFERENCE_DBM = -48.0
TOLERANCE_DB = 3.0
MATCH_MODES = ("bridge", "ray", "ray_relative", "ray_hidden")


def distance_loss(ap, points):
    return 10.0 * np.log10(np.sum((points - ap) ** 2, axis=-1) + 1.0)


def interval_peak(values, weights):
    """Return a point estimate and the weight inside its ±3 dB interval."""
    order = np.argsort(values, kind="stable")
    values, weights = values[order], weights[order]
    right = np.searchsorted(values, values + 2.0 * TOLERANCE_DB, side="right")
    accumulated = np.r_[0.0, np.cumsum(weights)]
    mass = accumulated[right] - accumulated[:-1]
    start = int(np.argmax(mass))
    stop = right[start]
    center = np.average(values[start:stop], weights=weights[start:stop])
    return (
        float(np.clip(center, values[stop - 1] - TOLERANCE_DB, values[start] + TOLERANCE_DB)),
        float(mass[start] / accumulated[-1]),
    )


def wall_match(cells, targets, ap, observed):
    """Compare AP rays without treating unobserved cells as free space."""
    ap = np.asarray(ap)
    anchors = np.array([p for p, _ in cells.values()])
    readings = np.array([v for _, v in cells.values()])
    points = np.concatenate((targets, anchors))
    n = len(targets)
    distance = np.linalg.norm(targets[:, None] - anchors, axis=-1)
    loss = distance_loss(ap, points)
    hits, unknown, occupied = [v[0] for v in observed.trace(ap[None], points, occupied_length=True)]
    bridge_hits, bridge_unknown = observed.trace(targets, anchors)
    drift = hits[:n, None] - hits[None, n:]
    unknown_gap = unknown[:n, None] - unknown[None, n:]
    thickness_gap = np.abs(occupied[:n, None] - occupied[None, n:])

    vectors = points - ap
    ranges = np.linalg.norm(vectors, axis=1)
    unit = vectors / np.maximum(ranges[:, None], 1e-9)
    common_range = np.minimum(ranges[:n, None], ranges[None, n:])
    ray_gap = np.linalg.norm(unit[:n, None] - unit[None, n:], axis=-1) * common_range
    normalized = readings + loss[n:]
    values = normalized[None] - loss[:n, None]
    relative = values - WALL_DB * drift
    missing = REFERENCE_DBM - normalized - WALL_DB * hits[n:]
    # Hidden loss carried by an anchor can only transfer over a shared ray.
    # Keep fractional dB from observed measurements and regularize extrapolation.
    ratio = (unknown[:n, None] + 0.5) / (unknown[None, n:] + 0.5)
    hidden = relative - np.clip(missing, 0.0, 2.0 * WALL_DB) * np.clip(ratio - 1.0, -0.7, 0.7)
    local = distance / 1.5 + bridge_hits * 1.75 + bridge_unknown / 1.0
    ray_cost = distance / 2.5 + ray_gap / 0.65 + bridge_hits * 0.9 + bridge_unknown / 2.0
    shape_cost = np.abs(unknown_gap) / 1.8 + thickness_gap / 0.45
    penalties = {
        "bridge": (local + shape_cost + 2.0 * np.abs(drift), values),
        "ray": (ray_cost + shape_cost + 1.75 * np.abs(drift), values),
        "ray_relative": (ray_cost + shape_cost + 0.55 * np.abs(drift), relative),
        "ray_hidden": (ray_cost + shape_cost + 0.55 * np.abs(drift), hidden),
    }

    same = ((distance <= 2.5) & (bridge_hits == 0) & (bridge_unknown <= 0.65)
            & (drift == 0) & (np.abs(unknown_gap) <= 0.8) & (thickness_gap <= 0.25))
    rows = []
    for i in range(n):
        candidates = np.flatnonzero(same[i])
        candidates = candidates[np.argsort(distance[i, candidates], kind="stable")[:12]]
        evidence = len(candidates) >= MIN_ANCHORS
        row = {"same_count": int(len(candidates)), "support_mass": 0.0,
               "same_side_dbm": None, "ray_gap_m": float(np.min(ray_gap[i]))}
        if evidence:
            nearby = distance[i, candidates]
            selected = values[i, candidates]
            estimate, mass = interval_peak(selected, np.exp(-(nearby - nearby.min()) / 1.0))
            count = np.count_nonzero(np.abs(selected - estimate) <= TOLERANCE_DB + 1e-9)
            row.update(support_mass=mass, same_side_dbm=estimate if mass >= 0.67 and count >= MIN_ANCHORS else None)
        for name, (cost, estimates) in penalties.items():
            ids = np.argsort(cost[i], kind="stable")[:24]
            weight = np.exp(-(cost[i, ids] - cost[i, ids[0]]))
            row["wall_" + name + "_dbm"], row["wall_" + name + "_mass"] = interval_peak(estimates[i, ids], weight)
        rows.append(row)
    return rows
