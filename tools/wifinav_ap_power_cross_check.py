"""Replay fixed routes on an AP-position/power grid and check measured power transfer."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from wifinav_power_sweep import metrics
from wifinav_rss_holdout import distances
from wifinav_spatial import score


def route_cells(line, grid, archive):
    points = np.asarray(line["points"])
    lengths = np.asarray(line["lengths"])
    centers = (points[:-1] + points[1:]) / 2.
    batches = [distances(batch, grid).argmin(axis=1) for batch in np.array_split(centers, 4)]
    indices = np.concatenate(batches)
    # The archive profiles are already split at cell boundaries. Recover
    # their exact cell values before applying the new fields.
    reference = np.asarray(line["archive"]["db"])
    for i in np.flatnonzero(archive[indices] != reference):
        gap = np.linalg.norm(grid - centers[i], axis=1)
        tied = (gap <= gap[indices[i]] + 1.e-9) & (archive == reference[i])
        matches = np.flatnonzero(tied)
        if len(matches) != 1:
            raise ValueError(f"cannot recover a unique archive cell for piece {i}")
        indices[i] = matches[0]
    np.testing.assert_array_equal(archive[indices], reference)
    return points, indices, lengths


def score_pair(short, detour, field):
    known = np.zeros(len(field), dtype=bool)
    results = []
    for parts in (short, detour):
        summary = score(parts, field, known)
        _, indices, lengths = parts
        summary["mean_dbm"] = float(np.average(field[indices], weights=lengths))
        results.append(summary)
    a, b = results
    choice = "shortest" if a["verdict"] == "pass" else "detour" if b["verdict"] == "pass" else "neither"
    return dict(shortest=a, detour=b, choice=choice,
                detour_minus_shortest_db=b["mean_dbm"]-a["mean_dbm"])


def minimum_feasible_power(parts, gain):
    levels = np.unique(-75. - gain[parts[1]])
    known = np.zeros(len(gain), dtype=bool)
    # Weak-edge membership changes only at these levels. Resolve the
    # strictly-less-than test on the upper side of each floating boundary.
    left, right = 0, len(levels)-1
    while left < right:
        mid = (left + right) // 2
        power = levels[mid] + 1.e-9
        if score(parts, gain + power, known)["verdict"] == "pass":
            right = mid
        else:
            left = mid + 1
    return float(levels[left])


def simulate(probe_dir, floor_dir, wall_m=.12):
    from wifinav_coverage import maps

    selection = json.loads((probe_dir / "selection.json").read_text())
    routes = json.loads((floor_dir / "result.json").read_text())["tasks"]
    with np.load(floor_dir / "inputs.npz") as data:
        archive = data["frozen"]
    groups = []
    power_boundaries = {}
    for ap in selection["chosen"]:
        path = probe_dir / f"ap{ap['rank']}" / "screens-0-192.npz"
        with np.load(path) as probe:
            rx = probe["xyz"]
            np.testing.assert_array_equal(probe["ap_floor_xyz"], ap["xyz"])
            if ap == selection["chosen"][0]:
                first_grid = rx
                parts = {}
                for name, trial in routes.items():
                    short = trial["geo"]
                    detour = trial["archive"]["alt"]
                    np.testing.assert_array_equal(np.array(short["points"])[[0,-1]],
                                                  np.array(detour["points"])[[0,-1]])
                    parts[name] = [route_cells(line, rx[:, ::2], archive) for line in (short, detour)]
            else:
                np.testing.assert_array_equal(rx, first_grid)
            gain = maps(probe, h=wall_m, tx_dbm=0.)[1]
            for name, pair in parts.items():
                short, detour = [minimum_feasible_power(route, gain) for route in pair]
                power_boundaries[f"{ap['rank']}/{name}"] = dict(
                    shortest_min_dbm=short, detour_min_dbm=detour,
                    detour_only_width_db=max(0., short-detour),
                )
            previous = np.ones(len(gain), dtype=bool)
            for tx_dbm in selection["tx_dbm"]:
                field = gain + tx_dbm
                np.testing.assert_allclose(field, maps(probe, h=wall_m, tx_dbm=tx_dbm)[1],
                                           rtol=0., atol=1.e-12)
                weak = field < -75.
                if (weak & ~previous).any():
                    raise ValueError("weak coverage grew after raising transmit power")
                previous = weak
                scored = {name:score_pair(*routes, field) for name, routes in parts.items()}
                groups.append(dict(ap=ap["rank"], power_dbm=tx_dbm, points=len(field),
                                   weak_points=int(weak.sum()), routes=scored))
        ap["probes_sha256"] = sha256(path.read_bytes()).hexdigest()
    return dict(selection=selection, configurations=groups, power_boundaries_dbm=power_boundaries)


def read_r2lab(path):
    pairs = {}
    for line in path.read_text().splitlines():
        source, receiver, level, chain = line.split()
        value = float(level)
        # The producer writes aggregate RSSI before chain RSSI, even for
        # a single enabled chain. Use the aggregate column at all powers.
        if not np.isfinite([value, float(chain)]).all():
            raise ValueError(f"expected single-chain radio map in {path}")
        if source == receiver or value == -100.:
            continue
        key = (source, receiver)
        if key in pairs or not -100. < value < 0.:
            raise ValueError(f"invalid directed link in {path}")
        pairs[key] = value
    return pairs


def measured(directory, channel):
    powers = np.array([5., 9., 14.])
    paths = [directory / f"r2-ch{channel}-p{int(p)}.txt" for p in powers]
    hashes = [sha256(path.read_bytes()).hexdigest() for path in paths]
    if len(set(hashes)) != len(hashes):
        raise ValueError("different power settings contain byte-identical input files")
    tables = [read_r2lab(path) for path in paths]
    links = sorted(set.intersection(*(set(table) for table in tables)))
    tx = np.array([source for source, _ in links])
    rx = np.array([receiver for _, receiver in links])
    nodes, anchor_links = np.unique(tx, return_index=True)
    labels = np.array([[table[link] for link in links] for table in tables])
    comparisons = {}
    for i, power in enumerate(powers):
        left, right = [j for j in range(len(powers)) if j != i]
        level = labels[[left, right]].mean(axis=0)
        slope = (labels[right] - labels[left]) / (powers[right] - powers[left])
        nominal_change = power - powers[[left, right]].mean()
        calibrated = np.empty(len(tx))
        pilot = np.empty(len(tx))
        for node in nodes:
            use = tx == node
            # Learn the shared power slope from other transmitters at only
            # the two non-test powers. The link-specific reference level is
            # available from those non-test samples at the target link.
            shared_slope = max(0., np.median(slope[~use]))
            calibrated[use] = level[use] + nominal_change * shared_slope
            # This deployment check allows six known links at the target
            # power, all on other transmitters. Select by identity only.
            pool = anchor_links[nodes != node]
            ids = pool[np.linspace(0, len(pool)-1, 6, dtype=int)]
            pilot[use] = level[use] + np.median(labels[i, ids] - level[ids])
        comparisons[str(int(power))] = dict(
            no_power=metrics(labels[i], level),
            nominal=metrics(labels[i], level + nominal_change),
            shared=metrics(labels[i], calibrated),
            six_pilot_links=metrics(labels[i], pilot),
        )
    shifts = {}
    for left, right in ((0, 1), (1, 2), (0, 2)):
        delta = labels[right] - labels[left]
        shifts[f"{int(powers[left])}_to_{int(powers[right])}"] = dict(
            median=float(np.median(delta)), p05_p95=np.percentile(delta, [5, 95]).tolist(),
            weakened_links=int((delta < 0.).sum()),
        )
    return dict(channel=channel, powers_dbm=powers.tolist(), link_counts=[len(table) for table in tables],
                links=len(links), transmitters=len(set(tx)), receivers=len(set(rx)),
                file_sha256=hashes,
                measured_changes_db=shifts,
                holdout=comparisons)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    simulation = sub.add_parser("sim")
    simulation.add_argument("inputs", type=Path)
    simulation.add_argument("floor", type=Path)
    simulation.add_argument("--wall-cm", type=int, choices=(10, 12, 15), default=12)
    measurement = sub.add_parser("r2lab")
    measurement.add_argument("inputs", type=Path)
    measurement.add_argument("--channel", type=int, choices=(1, 11), default=1)
    args = parser.parse_args()
    if args.mode == "sim":
        result = simulate(args.inputs, args.floor, args.wall_cm / 100.)
        if args.wall_cm != 12:
            result["wall_cm"] = args.wall_cm
    else:
        result = measured(args.inputs, args.channel)
    print(json.dumps(result, indent=2, allow_nan=False))
