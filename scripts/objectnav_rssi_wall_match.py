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


def wall_match(cells, targets, ap, observed, *, audit=False):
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

    tests = {
        "distance": distance <= 2.5,
        "bridge_obstacle": bridge_hits == 0,
        "bridge_unknown": bridge_unknown <= 0.65,
        "ap_crossings": drift == 0,
        "ap_unknown": np.abs(unknown_gap) <= 0.8,
        "ap_thickness": thickness_gap <= 0.25,
    }
    same = np.logical_and.reduce(list(tests.values()))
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
        if audit:
            row.update(match_audit(i, tests, ranges, unknown, distance, bridge_unknown,
                                   bridge_hits, values, ray_gap, penalties))
        rows.append(row)
    return rows


def match_audit(index, tests, ranges, unknown, distance, gaps, obstacles, values, ray_gap, penalties):
    """Record filter eliminations and additional causal candidates for offline comparison."""
    masks = {key: matrix[index] for key, matrix in tests.items()}
    d = distance[index]
    value = values[index]
    blocked = obstacles[index]
    gap = gaps[index]
    ray_offset = ray_gap[index]
    count = len(d)
    n_targets = len(ranges) - count
    corridor = masks["distance"] & masks["bridge_obstacle"]
    base = {
        "history_count": count,
        "target_ray_unknown_fraction": float(unknown[index] / max(ranges[index], 1e-9)),
        "close_known_boundary_m": float(gap[np.argmin(d)]),
        "closest_clear_bridge_m": float(np.min(d[blocked == 0])) if (blocked == 0).any() else None,
    }
    eligible = np.ones(count, dtype=bool)
    for name, mask in masks.items():
        eligible &= mask
        base["after_" + name] = int(eligible.sum())
        others = [other for label, other in masks.items() if label != name]
        base["without_" + name] = int(np.logical_and.reduce(others).sum())
    base["target_ray_known_m"] = float(ranges[index] - unknown[index])
    base["far_candidates"] = int((~masks["distance"]).sum())
    closest = np.argsort(d, kind="stable")[:6]
    local_gap = gap[closest]
    weights = np.exp(-(d[closest] - d[closest[0]]) / 0.85 - 2.0 * blocked[closest] - local_gap)
    base["near_peak_dbm"], base["near_peak_mass"] = interval_peak(value[closest], weights)
    cost = penalties["bridge"][0][index]
    anchor = int(cost.argmin())
    base["bridge_anchor_distance_m"] = float(d[anchor])
    base["bridge_anchor_unknown_m"] = float(gap[anchor])
    base["bridge_anchor_min_n"] = float(np.min(d))
    base["bridge_anchor_delta_db"] = float(value[anchor] - value[np.argmin(d)])
    base["bridge_anchor_dbm"] = float(value[anchor])
    base["soft_ray_gap_m"] = float(ray_offset[anchor])
    base["best_bridge_unknown_m"] = float(np.min(gap[corridor])) if corridor.any() else None
    base["ap_prefix_known_m"] = float((ranges[n_targets:] - unknown[n_targets:])[anchor])
    return base
