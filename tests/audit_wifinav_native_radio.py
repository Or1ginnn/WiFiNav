"""Read-only Train audit for repeated radio samples and geometrically remote grid labels."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import habitat_sim
import numpy as np
from scipy.spatial import cKDTree

from solve_objectnav_rssi_graph import navigation_mesh_path
from wifinav_collect import BASE, PACKAGE, INDEX, MAP_SOURCE, check, commit, digest, load, verified
from wifinav_native_inputs import native_frames


def path_length(pf, a, b):
    path = habitat_sim.ShortestPath()
    path.requested_start = pf.snap_point(a)
    path.requested_end = pf.snap_point(b)
    if not np.isfinite([path.requested_start, path.requested_end]).all():
        return None
    return float(path.geodesic_distance) if pf.find_path(path) else None


def audit(folder, task, mask):
    for file, sha in load(folder/"done.json")["sha"].items():
        verified(folder/file, sha)
    scene, floor = task["scene"], task["floor"]
    geom = load(BASE/"radio02"/(scene+".geometry.json"))
    pf = habitat_sim.PathFinder()
    check(pf.load_nav_mesh(str(navigation_mesh_path(geom))), "Missing navmesh")
    with np.load(verified(BASE/"radio02"/f"{scene}.{floor}.npz", mask["channel_sha"])) as field:
        cells, clean = field["xyz"], field["clean"]
        tree = cKDTree(cells[:, [0,2]])
        xyz = np.asarray(load(folder/"navigation.json")["trace"]["positions"][:-1])
        distances, ids = tree.query(xyz[:, [0,2]])
        with np.load(folder/"history.npz") as history:
            radio, ok, csi, pose = (history[k] for k in ("rssi", "received", "csi", "pose"))
        check(np.array_equal(csi, field["csi"][ids]), "Unexpected CSI")
        check(np.array_equal(radio, field["measured"][ids], equal_nan=True), "Unexpected RSSI")
    changed = np.abs(np.angle(np.exp(1j*np.diff(pose[:,2])))) > .1
    turns = changed & (np.linalg.norm(np.diff(pose[:,:2],axis=0),axis=1) < 1e-5) & ok[1:] & ok[:-1]
    totals = Counter(states=len(ids), received=int(ok.sum()), sampled_cells=len(set(ids[ok])),
                     turns=int(turns.sum()), same_csi=int(np.all(csi[1:]==csi[:-1], axis=(1,2))[turns].sum()))
    flagged = []

    def inspect(kind, step, j, point, distance, cell, value):
        length = path_length(pf, point, cells[cell])
        # Triage thresholds only. Do not change official labels or the denominator.
        if distance > .15 or length is None or length > distance + .3:
            flagged.append(dict(kind=kind, step=step, index=j, horizontal_m=float(distance),
                                walking_m=length, cell=int(cell), dbm=value))
            totals["check_"+kind] += 1

    for i, (point, distance, cell) in enumerate(zip(xyz, distances, ids)):
        inspect("receiver", i, None, point, distance, cell, float(radio[i]) if ok[i] else None)
    world = {(i,j):q for i,j,q,_ in load(folder/"robot.eval.json")["checks"]}
    labels = {(i,j):(reason,tr,ds) for i,j,reason,tr,ds in load(folder/"labels.json")}
    groups = defaultdict(list)
    for i, _, view, _ in native_frames(folder):
        for j, point in enumerate(view["frontier_xy"]):
            reason, truth, d = labels.pop((i,j))
            if reason not in ("usable","unknown"):
                continue
            q = np.asarray(world[i,j])
            distance, cell = tree.query(q[[0,2]])
            check(abs(distance-d) < 1e-6, "Different sampling distance")
            inspect(reason, i, j, q, distance, cell, truth)
            if truth is None:
                continue
            key = tuple(np.rint(np.array(point)/.2))
            totals["usable"] += 1
            if not groups[key] and truth < -75:
                totals["weak"] += 1
                prefix = np.flatnonzero(ok[:i+1])[::-1]
                if not len(prefix):
                    totals["abstain_weak"] += 1
                else:
                    gaps = np.linalg.norm(pose[prefix,:2]-point, axis=1)
                    t = prefix[gaps.argmin()]
                    if radio[t] >= -75:
                        totals["miss"] += 1
                        totals["miss_gt_1m"] += int(gaps.min() > 1.)
                        totals["miss_gt_2m"] += int(gaps.min() > 2.)
                        walk = path_length(pf, xyz[t], q)
                        totals["miss_detour_gt_1m"] += int(walk is not None and walk > gaps.min()+1.)
            groups[key].append(truth)
    check(not labels, "Missing frame")
    totals.update(unique=len(groups), repeated=sum(len(g)>1 for g in groups.values()),
                  mixed_severity=sum(min(g)<-75<=max(g) for g in groups.values()))
    return dict(scene=scene, totals=totals, max_repeats=max(map(len,groups.values()),default=0), flagged=flagged)


def main(batch, limit):
    manifest = load(batch/"manifest.json")
    sha = digest(batch/"manifest.json")
    check(manifest["map_source"] == MAP_SOURCE and manifest["index"] == INDEX
          and 0 < limit <= len(manifest["tasks"]), "Invalid sample")
    idx = load(verified(PACKAGE/"index.json", INDEX))
    totals, rows = Counter(), []
    for i, task in enumerate(manifest["tasks"][:limit]):
        folder = batch/"tasks"/f"{i:05d}"
        record = load(folder/"done.json")
        check(task["partition"] == "train" and record["manifest"] == sha and record["task"] == task, "Batch mismatch")
        row = audit(folder, task, idx["masks"][task["scene"]+"/"+task["floor"]])
        totals.update(row["totals"])
        rows.append(row)
    print(json.dumps(dict(commit=commit(), manifest=sha, totals=totals, rows=rows), allow_nan=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]))
