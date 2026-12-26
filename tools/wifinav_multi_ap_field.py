"""Replay one or more concurrent APs on the same HM3D receiver grid.

Each physical position has a screen-probe archive and an independent effective
power. A receiver uses exactly one link on each segment. The best-at-every-cell
policy is an upper bound. The hysteresis policy has no scanning delay, handoff
outage or interference model. Neither result changes the benchmark labels.
"""
import argparse
import hashlib
from itertools import product
import json
from pathlib import Path

import numpy as np

from wifinav_ap_power_cross_check import route_cells
from wifinav_coverage import maps
from wifinav_spatial import score


def fields(gains, powers):
    """Return AP-by-cell RSSI in dBm for a vector of effective AP settings."""
    gains, powers = np.asarray(gains, float), np.asarray(powers, float)
    if gains.ndim != 2 or not all(gains.shape) or powers.shape != (len(gains),):
        raise ValueError("expected a nonempty gain table and one power per AP")
    if not np.isfinite(gains).all() or not np.isfinite(powers).all():
        raise ValueError("invalid link gain or AP power")
    return gains + powers[:, None]


def associations(rss, initial, margin):
    """Column indices along the route are chronological, even on repeated cells."""
    if not np.isfinite(margin) or margin < 0 or not 0 <= initial < len(rss):
        raise ValueError("invalid handoff margin or initial AP")
    best = np.argmax(rss, axis=0)
    sticky = np.empty_like(best)
    current = initial
    for j, candidate in enumerate(best):
        diff = rss[candidate, j] - rss[current, j]
        if diff > 0 and diff >= margin:
            current = candidate
        sticky[j] = current
    return dict(fixed=np.full_like(best, initial), ideal=best, hysteresis=sticky)


def replay(pair, rss, initial, margin, ap_ids):
    """Both candidate walks begin with the same AP at the common start."""
    result = {}
    samples = {}
    for label, (points, ids, lengths) in zip(("shortest", "detour"), pair):
        local = rss[:, ids]
        seq = np.arange(len(ids))
        samples[label + "_cell"] = ids
        samples[label + "_length_m"] = lengths
        for key, serving in associations(local, initial, margin).items():
            values = local[serving, seq]
            # Score by segment rather than global cell. A revisit can be
            # associated with a different AP under a history-dependent policy.
            detail = score((points, seq, lengths), values, np.zeros(len(ids), bool))
            detail.update(mean_dbm=float(np.average(values, weights=lengths)),
                          handoffs=int(np.count_nonzero(np.diff(np.r_[initial, serving]))))
            result.setdefault(key, {})[label] = detail
            samples[label + "_" + key + "_ap"] = ap_ids[serving]
    for p in result.values():
        a, b = p["shortest"], p["detour"]
        p.update(start_ap=int(ap_ids[initial]), detour_minus_shortest_db=b["mean_dbm"]-a["mean_dbm"],
                 choice="shortest" if a["verdict"] == "pass" else
                        "detour" if b["verdict"] == "pass" else "neither")
    return result, samples


def read_probes(root, selection, grid):
    """Reject mixing receiver grids, sampling patterns or source scenes."""
    gains, inputs = [], []
    common = None
    for row in selection["chosen"]:
        path = root / f"ap{row['rank']}" / f"screens-0-{selection['probes']}.npz"
        with np.load(path) as p:
            np.testing.assert_array_equal(p["xyz"], grid)
            np.testing.assert_array_equal(p["ap_floor_xyz"], row["xyz"])
            if int(p["turn"]) != 0 or p["counts"].shape != (selection["probes"]+1, len(grid), 3):
                raise ValueError("unexpected rotation or probe count")
            meta = [p[name] for name in ("rx", "field", "sample", "carrier_hz")]
            if common is None:
                common = meta
            else:
                for a, b in zip(meta, common):
                    np.testing.assert_array_equal(a, b)
            gains.append(maps(p, tx_dbm=0.)[1])
            inputs.append(dict(**row, probe_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    return np.asarray(gains), inputs


def layouts(n, powers, sweep):
    """An off AP is absent, not a transmitter at 0 dBm."""
    if sweep is not None:
        if powers is not None or not sweep or len(set(sweep)) != len(sweep):
            raise ValueError("specify distinct sweep settings without individual layouts")
        for row in product([None, *sweep], repeat=n):
            active = [j for j, value in enumerate(row) if value is not None]
            if active:
                yield active, [row[j] for j in active]
    else:
        if not powers or any(len(row) != n for row in powers):
            raise ValueError("each layout requires one power per selected AP")
        for row in powers:
            yield list(range(n)), row


def run(root, floor, output, margin=3., aps=None, powers=None, sweep=None):
    settings = json.loads((root / "selection.json").read_text())
    lookup = {ap["rank"]: ap for ap in settings["chosen"]}
    if len(lookup) != len(settings["chosen"]):
        raise ValueError("duplicate AP rank")
    if aps is None:
        aps = list(lookup)
    if not aps or len(set(aps)) != len(aps) or not set(aps).issubset(lookup):
        raise ValueError("AP ranks must be distinct entries in selection.json")
    settings["chosen"] = [lookup[i] for i in aps]
    if powers is None and sweep is None:
        powers = [[power]*len(aps) for power in settings["tx_dbm"]]
    routes = json.loads((floor / "result.json").read_text())["tasks"]
    with np.load(floor / "inputs.npz") as data:
        grid, archive = data["xyz"], data["frozen"]
    gains, inputs = read_probes(root, settings, grid)
    pairings = {}
    for name, trial in routes.items():
        pair = [route_cells(line, grid[:, ::2], archive) for line in (trial["geo"], trial["archive"]["alt"])]
        np.testing.assert_array_equal(pair[0][0][[0, -1]], pair[1][0][[0, -1]])
        start_cell = np.linalg.norm(grid[:, ::2] - pair[0][0][0], axis=1).argmin()
        pairings[name] = (pair, start_cell)

    output.mkdir(parents=True, exist_ok=True)
    report = dict(scene=settings["scene"], aps=inputs, points=len(grid), grid_m=settings["grid_m"],
                  probes=settings["probes"], margin_db=margin, tie_break="first AP in input order",
                  model="independent RSSI, one serving AP, no handoff penalty or interference", layouts=[])
    for i, (active, config) in enumerate(layouts(len(aps), powers, sweep)):
        ap_ids = np.asarray(aps)[active]
        rss = fields(gains[active], config)
        winner = np.argmax(rss, axis=0)
        upper = np.max(rss, axis=0)
        summary = dict(ap_ids=ap_ids.tolist(), powers_dbm=config, weak_by_ap=(rss < -75.).sum(axis=1).tolist(),
                       ideal_weak=int((upper < -75.).sum()),
                       strongest_by_ap=np.bincount(winner, minlength=len(ap_ids)).tolist(),
                       archive=f"layout-{i:03d}.npz", tasks={})
        arrays = dict(xyz=grid, ap_ids=ap_ids, powers_dbm=np.asarray(config), per_ap_dbm=rss,
                      ideal_ap=ap_ids[winner], ideal_dbm=upper)
        for name, (pair, start) in pairings.items():
            values, samples = replay(pair, rss, winner[start], margin, ap_ids)
            summary["tasks"][name] = values
            arrays.update({f"task_{name}_{k}": v for k, v in samples.items()})
        summary["policies"] = {}
        for key in ("fixed", "ideal", "hysteresis"):
            cases = [row[key] for row in summary["tasks"].values()]
            both = [c[side] for c in cases for side in ("shortest", "detour")]
            summary["policies"][key] = dict(
                shortest_pass=sum(c["choice"] == "shortest" for c in cases),
                detour_required=sum(c["choice"] == "detour" for c in cases),
                neither=sum(c["choice"] == "neither" for c in cases),
                weak_m=sum(s["exposed"] for s in both), longest_m=max(s["peak"] for s in both),
                handoffs=sum(s["handoffs"] for s in both),
                mean_abs_pair_delta_db=float(np.mean([abs(c["detour_minus_shortest_db"]) for c in cases])))
        np.savez_compressed(output / summary["archive"], **arrays)
        report["layouts"].append(summary)
    (output / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probes", type=Path)
    parser.add_argument("floor", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--margin", type=float, default=3., help="handoff advantage in dB")
    parser.add_argument("--aps", nargs="+", type=int, help="subset of AP ranks in desired order")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--powers", nargs="+", type=float, action="append",
                      help="repeat per layout, one effective dBm per AP in order")
    mode.add_argument("--sweep", nargs="+", type=float,
                      help="all nonempty subsets and powers, producing (1+levels)^APs - 1 layouts")
    args = parser.parse_args()
    run(args.probes, args.floor, args.output, args.margin, args.aps, args.powers, args.sweep)
