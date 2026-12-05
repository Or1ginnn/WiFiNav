#!/usr/bin/env python3
"""Rebuild paired known-AP RSSI labels for the five scene-disjoint map archives."""
import argparse
import csv
import gzip
import json
from pathlib import Path

import numpy as np

from audit_objectnav_ap_receiver import TURN_DEGREES, WAVELENGTH, make_scene, sampled_receiver_poses, simulate
from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_known_ap_csi import SIDES, read
from audit_objectnav_rssi_repair_transfer import SCENES, sources
from audit_objectnav_rssi_unknown_map import UNKNOWN_CUTOFF, prediction_rows, report
from audit_objectnav_rssi_unknown_map import __file__ as GUARD_SCRIPT
from audit_objectnav_wireless_reception import MAX_INTERACTIONS

CAPTURE = ROOT / "runtime/diagnostics/objectnav_rssi_wall_repair_20261204/fresh01"
MANIFEST_SHA = "96c598a182a4da754affd0c32c88b0b1f12b7e74a7d96db04482d460c01b7825"
PROTOCOL_SHA = "d8683fd70c2ff7da0756f7f6dc015857981044c2f54537c1e0057ccf8417811a"


def inputs():
    meta, selected = sources()
    manifest = verified_json(CAPTURE / "manifest.json", MANIFEST_SHA)
    protocol = verified_json(CAPTURE / "protocol.json", PROTOCOL_SHA)
    if set(selected) != set(manifest["cases"]) or protocol["manifest_sha256"] != MANIFEST_SHA:
        raise ValueError("Captured cohort changed")
    return meta, selected, manifest, protocol


def geometry_and_map(case, manifest, protocol):
    spec = manifest["cases"][case]
    geometry = verified_json(CAPTURE / f"{case}.geometry.json", spec["geometry_sha256"])
    path = CAPTURE / f"{case}.map.jsonl.gz"
    if digest(path) != protocol["captures"][case]["maps_sha256"]:
        raise ValueError("Observed map changed")
    return spec, geometry, path


def prepare(target):
    import habitat_sim

    from audit_objectnav_rssi_wall_match import candidates_at
    from objectnav_floor_protocol import SingleFloor
    from run_objectnav_eval import VLFM_APEXNAV_PROFILE

    meta, selected, manifest, protocol = inputs()
    profile = verified_json(VLFM_APEXNAV_PROFILE, meta["execution_profile_sha256"])
    features = CAPTURE / "features.csv"
    if digest(features) != protocol["feature_sha256"] or habitat_sim.__version__ != meta["habitat_sim_version"]:
        raise ValueError("Archived candidate context changed")
    with features.open(encoding="utf-8-sig", newline="") as stream:
        previous = {(r["case"], int(r["step"]), int(r["candidate"])): (float(r["x"]), float(r["z"]))
                    for r in csv.DictReader(stream)}
    prepared = {}
    for case, row in sorted(selected.items()):
        spec, geometry, path = geometry_and_map(case, manifest, protocol)
        task, = geometry["tasks"]
        floor = geometry["floors"][spec["floor"]]
        frames = np.asarray(row["trace"]["positions"])
        episode = {"start_position": frames[0], "start_rotation": task["start_rotation"]}
        finder = habitat_sim.PathFinder()
        mesh = ROOT / geometry["navmesh"]
        if digest(mesh) != spec["mesh_sha256"] or not finder.load_nav_mesh(str(mesh)):
            raise ValueError("NavMesh changed or did not load")
        rule = SingleFloor(finder, floor["y"], geometry["config"]["floor_tolerance_m"],
                           profile["stop_radius_m"], profile["max_actions"])
        decisions, options_count = [], 0
        with gzip.open(path, "rt") as stream:
            for line in stream:
                step, snapshot = json.loads(line)
                points = candidates_at(step, snapshot, frames, episode, rule)
                for ordinal, point in enumerate(points, 1):
                    prior = previous.pop((case, step, ordinal), None)
                    if prior is not None and not np.allclose(np.asarray(point)[::2], prior, atol=1e-6, rtol=0):
                        raise ValueError("Candidate moved from archived position")
                if points:
                    decisions.append((step, points))
                    options_count += len(points)
        receipt = protocol["captures"][case]
        if options_count != receipt["scored"] + receipt["no_ap"]:
            raise ValueError("Candidate count differs from archived replay")
        prepared[case] = decisions
        print(case, options_count, flush=True)
    if previous:
        raise ValueError("Archived candidate missing")
    write(target, {"source_commit": commit(), "manifest_sha256": MANIFEST_SHA,
                   "protocol_sha256": PROTOCOL_SHA, "decisions": prepared})


def score_task(world, structure, case, spec, geometry, trace, decisions, map_path):
    if not decisions:
        return [], []
    floor = geometry["floors"][spec["floor"]]
    ap, = floor["candidates"]
    row = {**spec, "case": case}
    steps, positions, offsets, _ = sampled_receiver_poses(
        trace, geometry, TURN_DEGREES, spec["scored_actions"])
    _, history, _ = simulate(world, structure, geometry, row, positions, offsets,
                             max_interactions=MAX_INTERACTIONS, deterministic=True, consolidate_rays=True)
    samples = [{"step": int(step), "received": packet is not None, "position_xyz": xyz.tolist(),
                "rssi_dbm": packet[0] if packet is not None else None}
               for step, xyz, packet in zip(steps, positions, history, strict=True)]
    points = sorted({tuple(xyz) for _, options in decisions for xyz in options})
    labels = []
    for start in range(0, len(points), 96):
        xyz = np.array(points[start:start + 96])
        fixed_yaw = np.broadcast_to(SIDES * WAVELENGTH / 4, (len(xyz), 4, 2))
        _, _, evidence = simulate(world, structure, geometry, row, xyz, fixed_yaw,
                                 max_interactions=MAX_INTERACTIONS, deterministic=True, consolidate_rays=True)
        labels.extend(evidence)
    by_xyz = {point: label for point, label in zip(points, labels, strict=True)}
    floor_settings = {"ap_xyz": ap["xyz"], "height_m": geometry["config"]["ap_height_above_floor_m"]
                      - geometry["config"]["rx_height_above_floor_m"]}
    options = [(step, [{"xyz": xyz, "truth_dbm": by_xyz[tuple(xyz)]["clean_dbm"],
                        "blocked": by_xyz[tuple(xyz)]["blocked"]} for xyz in points])
               for step, points in decisions]
    rows = prediction_rows(case, case.split(".")[0], floor_settings, options, samples, map_path)
    return rows, samples


def score(prepared_path, scene, target):
    import drjit as dr

    dr.set_thread_count(2)
    _, selected, manifest, protocol = inputs()
    prepared = read(prepared_path)
    if (prepared["manifest_sha256"] != MANIFEST_SHA or prepared["protocol_sha256"] != PROTOCOL_SHA
            or set(prepared["decisions"]) != set(selected)):
        raise ValueError("Prepared candidates differ from the frozen split")
    scratch = target.with_suffix("")
    scratch.mkdir()
    world = None
    results, tasks, poses = [], [], {}
    for case, original in sorted(selected.items()):
        if original["scene"] != scene:
            continue
        tasks.append(case)
        spec, geometry, path = geometry_and_map(case, manifest, protocol)
        if world is None:
            world, structure = make_scene(geometry, scratch)
        decisions = prepared["decisions"][case]
        if not decisions:
            continue
        rows, samples = score_task(world, structure, case, spec, geometry, original["trace"], decisions, path)
        results.extend(rows)
        poses[case] = samples
        print(case, "candidate positions", len({tuple(r["xyz"]) for r in rows}),
              "received packets", sum(sample["received"] for sample in samples), flush=True)
    write(target, {"commit": commit(), "prepared_sha256": digest(prepared_path), "tasks": tasks,
                   "manifest_sha256": MANIFEST_SHA, "script_sha256": digest(Path(__file__)),
                   "guard_sha256": digest(Path(GUARD_SCRIPT)),
                   "rules": {"unknown_cutoff": UNKNOWN_CUTOFF}, "poses": poses, "rows": results})


def finish(folder, target):
    parts = {scene: read(folder / f"{scene}.json") for scene in sorted(SCENES)}
    fingerprint = {(s["commit"], s["prepared_sha256"], s["script_sha256"], s["guard_sha256"])
                   for s in parts.values()}
    if len(fingerprint) != 1:
        raise ValueError("Mixed validation versions")
    rows = [r for part in parts.values() for r in part["rows"]]
    tasks = sum(len(part["tasks"]) for part in parts.values())
    version, prepared_sha, script_sha, guard_sha = fingerprint.pop()
    write(target, {"commit": version, "prepared_sha256": prepared_sha, "script_sha256": script_sha,
                   "guard_sha256": guard_sha, "manifest_sha256": MANIFEST_SHA,
                   "task_count": tasks, "rules": {"unknown_cutoff": UNKNOWN_CUTOFF}, "scores": report(rows)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "score", "summary"))
    parser.add_argument("target", type=Path)
    parser.add_argument("--prepared", type=Path)
    parser.add_argument("--scene", choices=SCENES)
    parser.add_argument("--folder", type=Path)
    args = parser.parse_args()
    if args.stage == "prepare":
        prepare(args.target)
    elif args.stage == "score":
        score(args.prepared, args.scene, args.target)
    else:
        finish(args.folder, args.target)
