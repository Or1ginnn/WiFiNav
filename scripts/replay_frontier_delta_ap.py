"""Reconstruct causal RobotAP prefixes and audit label conventions on archived trajectories."""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path

import numpy as np

from audit_objectnav_ap_receiver import WAVELENGTH, make_scene, simulate
from audit_objectnav_frontier_prediction import commit, digest, write
from audit_objectnav_wireless_reception import MAX_INTERACTIONS
from objectnav_robot_ap import RobotAP, action_odometry
from pilot_robot_frontier_data import inputs

SOURCES = ("scale01", "distance_holdout01", "transformer_holdout01")


def read(path):
    return json.loads(path.read_text())


def prefixes(poses, packets, recorded):
    tracker = RobotAP()
    if len(recorded) != len(packets) or len(packets) != len(poses):
        raise ValueError("Mismatched schedule")
    results = []
    for pose, packet, (step, xy, db) in zip(poses, packets, recorded):
        if not np.allclose(pose[:2], xy, rtol=0, atol=1e-6):
            raise ValueError("Coordinate mismatch")
        matching = (packet is None and db is None) or (
            db is not None and packet is not None and abs(packet[0] - db) <= 1e-4)
        tracker.observe(pose, packet if matching else None)
        if packet is not None and matching or not results:
            estimate = tracker.estimate(step)
        results.append(dict(estimate, step=step, matched=matching))
    return results


def worker(job):
    import drjit as dr
    dr.set_thread_count(2)
    data, out, scene, cases = job
    scratch = out / scene
    scratch.mkdir()
    world, structure = make_scene(inputs(data, cases[0])[1], scratch)
    sides = np.array([[-1, -1], [-1, 1], [1, -1], [1, 1]])
    for case in cases:
        spec, geom, trace = inputs(data, case)
        rx = data / f"{case}.rx.json"
        recorded = read(rx)
        steps = np.array([s[0] for s in recorded])
        assert np.array_equal(steps, np.arange(0, steps[-1]+1, 3))
        poses = np.array(list(action_odometry(trace["actions"][:steps[-1]])))[steps]
        xyz = np.array(trace["positions"])[steps]
        q = geom["tasks"][0]["start_rotation"]
        heading = 2*np.arctan2(q[1], q[3]) + poses[:, 2]
        right = np.column_stack([np.cos(heading), np.sin(heading)])
        forward = np.column_stack([-np.sin(heading), np.cos(heading)])
        offsets = (right[:, None, :]*sides[None, :, :1] + forward[:, None, :]*sides[None, :, 1:])*WAVELENGTH/4

        def ray(pos, array):
            return simulate(world, structure, geom, dict(spec, case=case), pos, array,
                            max_interactions=MAX_INTERACTIONS, deterministic=True, consolidate_rays=True)

        _, packets, clean = ray(xyz, offsets)
        estimates = prefixes(poses, packets, recorded)
        # Privileged same-point controls are never read by the prediction code.
        if data.name != "scale01":
            fixed = np.broadcast_to(sides*WAVELENGTH/4, offsets.shape)
            _, _, orientation = ray(xyz, fixed)
            flat = xyz.copy()
            flat[:, 1] = geom["floors"][spec["floor"]]["y"]
            _, _, scoring = ray(flat, fixed)
            write(out/f"{case}.control.json", [
                [t, db, a["clean_dbm"], b["clean_dbm"], c["clean_dbm"], e["matched"]]
                for (t, _, db), a, b, c, e in zip(recorded, clean, orientation, scoring, estimates)])
        write(out/f"{case}.ap.json", dict(rx_sha=digest(rx), estimates=estimates))
    return scene, len(cases)


def main(base, out, jobs):
    out.mkdir()
    frozen = base/"transformer_postwarm01"
    ids = {r[0] for f in ("fit_rows.json", "calibration_rows.json") for r in read(frozen/f)}
    tasks = []
    for src in SOURCES:
        data = base/src
        (out/src).mkdir()
        groups = defaultdict(list)
        for case, spec in read(data/"manifest.json")["cases"].items():
            if src != "scale01" or case in ids:
                groups[spec["scene"]].append(case)
        tasks.extend((data, out/src, scene, cases) for scene, cases in groups.items())
    write(out/"config.json", dict(commit=commit(), jobs=jobs, max_interactions=MAX_INTERACTIONS,
          sources={src: digest(base/src/"manifest.json") for src in SOURCES}))
    with ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("spawn")) as pool:
        results = []
        for item in pool.map(worker, tasks):
            print(item, flush=True)
            results.append(item)
    write(out/"done.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    main(args.base, args.out, args.jobs)
