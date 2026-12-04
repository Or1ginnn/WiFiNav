#!/usr/bin/env python3
"""Build a disjoint archive replay for the RSSI repair without changing any actions."""

import argparse
from bisect import bisect_right
import gzip
import json
import math
import os
from pathlib import Path
import pickle
import subprocess

import numpy as np

from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_rssi_wall_match import DIAG, DEVELOPMENT_SCENES, DIAGNOSED_SCENES, HOLDOUT_SCENES
from audit_objectnav_rssi_wall_repair import audited_features, save_rows

ARCHIVE = DIAG / "objectnav_vlfm_20261129_apex20/results"
ARCHIVE_SHA = "3320ec9316f5d18beaefc74040e4696d00eccc2dd66e04743c71adb2edffb126"
METADATA_SHA = "22d6a1d77e819f5fa8e0a0c0d1b53c5c1dec6fe0a42f424303164555def605ac"
SCENES = ("DBBESbk4Y3k", "g7hUFVNac26", "hWDDQnSDMXb", "j2EJhFEQGCL", "vDfkYo5VqEQ")
TASKS_PER_SCENE = 2
STRIDE = 3


def sources():
    assert not set(SCENES) & (DEVELOPMENT_SCENES | DIAGNOSED_SCENES | HOLDOUT_SCENES)
    meta = verified_json(ARCHIVE / "metadata.json", METADATA_SHA)
    assert meta["split"] == "train" and meta["track"] == "no_signal"
    results = verified_json(ARCHIVE / "results.json", ARCHIVE_SHA)
    selected = {}
    for scene in SCENES:
        rows = sorted((r for r in results if r["scene"] == scene), key=lambda r: r["source_row"])
        assert len(rows) == 4
        for row in rows[:TASKS_PER_SCENE]:
            selected[f"{scene}.{row['source_row']}"] = row
    return meta, selected


def prepare(output):
    from objectnav_floor_protocol import load_scene
    from run_objectnav_sim_compare import scene_inputs

    meta, selected = sources()
    inputs = {s["scene"]: (p, cfg, s) for p, cfg, s, _ in scene_inputs(meta)}
    output.mkdir()
    cases = {}
    originals = {}
    for case, row in selected.items():
        scene = row["scene"]
        manifest, config, definition = inputs[scene]
        if scene not in originals:
            originals[scene], _, _ = load_scene(manifest, definition, config, split="train")
        geometry = originals[scene]
        task, = [r for r in geometry["tasks"] if r["source_row"] == row["source_row"]]
        floor = geometry["floors"][task["floor"]]
        ap, = [r for r in floor["candidates"] if r["id"] == "AP-01"]
        mesh = meta["meshes"][scene]
        assert digest(ROOT / mesh["path"]) == mesh["sha256"]
        case_geometry = {**geometry, "tasks": [task], "navmesh": mesh["path"],
                         "floors": {task["floor"]: {**floor, "candidates": [ap]}},
                         "source_sha256": {**geometry["source_sha256"], mesh["path"]: mesh["sha256"]}}
        path = output / f"{case}.geometry.json"
        write(path, case_geometry)
        cases[case] = {"floor": task["floor"], "geometry_sha256": digest(path),
                       "mesh_sha256": mesh["sha256"], "source_scene_geometry_sha256": definition["geometry_sha256"],
                       "scored_actions": row["navigation"]["scored_actions"]}
    write(output / "manifest.json", {"commit": commit(), "archive_sha256": ARCHIVE_SHA,
          "metadata_sha256": METADATA_SHA, "profile_sha256": meta["execution_profile_sha256"],
          "model_receipt_sha256": meta["model_receipt_sha256"], "vlfm_revision": meta["policy_revision"],
          "scenes": SCENES, "cases": cases,
          "rule": "First two source row IDs of each of five disjoint archived train scenes, regardless of score.",
          "mesh": "Frozen original Habitat mesh, not the rebuilt 5 cm mesh."})


def receive(output, scene):
    import drjit as dr
    import mitsuba as mi
    from audit_objectnav_ap_receiver import TURN_DEGREES, make_scene, sampled_receiver_poses, simulate
    from audit_objectnav_wireless_reception import MAX_INTERACTIONS
    from objectnav_receiver_v2 import APTrack, localize, select_ap_position

    dr.set_thread_count(2)
    _, selected = sources()
    manifest = json.loads((output / "manifest.json").read_bytes())
    assert manifest["commit"] == commit()
    scratch = output / f"receiver_{scene}"
    scratch.mkdir()
    world = None
    results = {}
    for case, row in selected.items():
        if row["scene"] != scene:
            continue
        spec = manifest["cases"][case]
        data = verified_json(output / f"{case}.geometry.json", spec["geometry_sha256"])
        if world is None:
            world, structure = make_scene(data, scratch)
        last = spec["scored_actions"]
        steps, positions, offsets, _ = sampled_receiver_poses(row["trace"], data, TURN_DEGREES, last)
        _, packets, _ = simulate(world, structure, data, {**spec, "case": case}, positions, offsets,
                                 max_interactions=MAX_INTERACTIONS, deterministic=True, consolidate_rays=True)
        tracker = APTrack()
        timeline = []
        for index, (step, packet) in enumerate(zip(steps, packets)):
            if packet is None:
                continue
            p = positions[:index + 1, [0, 2]] * [1.0, -1.0]
            bounds = p.min(axis=0) - 8.0, p.max(axis=0) + 8.0
            point, details = localize(p, offsets[:index + 1], packets[:index + 1], bounds)
            xz = None if point is None else [point[0], -point[1]]
            state = tracker.update(int(step), xz, details)
            timeline.append([int(step), select_ap_position(state, details)["point_xz"]])
        results[case] = {"timeline": timeline, "positions_sampled": len(steps), "packets": len(timeline)}
        print(case, "received", len(timeline), "accepted", sum(v is not None for _, v in timeline), flush=True)
    assert len(results) == TASKS_PER_SCENE
    write(scratch / "receipt.json", {"commit": commit(), "manifest_sha256": digest(output / "manifest.json"),
                                    "backend": mi.variant(), "cases": results})


def capture_features(output, gpu):
    import habitat_sim
    from audit_objectnav_ap_local_map import ObservedMap
    from audit_objectnav_frontier_numeric_inputs import CAPTURE_SHA, capture_module
    from audit_objectnav_rssi_wall_match import candidates_at
    from objectnav_floor_protocol import SingleFloor, load_scene
    from objectnav_rssi_sensor import PointRSSI
    from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE
    from run_objectnav_sim_compare import scene_inputs
    from run_objectnav_vlfm_rssi_pilot import radio_env
    from run_objectnav_vlfm_rssi_prediction import observed_prefix

    meta, selected = sources()
    manifest = json.loads((output / "manifest.json").read_bytes())
    manifest_sha = digest(output / "manifest.json")
    assert manifest["archive_sha256"] == ARCHIVE_SHA and manifest["metadata_sha256"] == METADATA_SHA
    assert set(selected) == set(manifest["cases"])
    assert habitat_sim.__version__ == meta["habitat_sim_version"]
    profile = verified_json(VLFM_APEXNAV_PROFILE, meta["execution_profile_sha256"])
    capture = capture_module()
    definitions = {s["scene"]: (p, cfg, s) for p, cfg, s, _ in scene_inputs(meta)}
    episodes = {}
    for scene in SCENES:
        path, config, definition = definitions[scene]
        _, episodes[scene], _ = load_scene(path, definition, config, split="train")
    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"], "CUDA_VISIBLE_DEVICES": "",
           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    argv = [os.environ["WIFINAV_VLFM_PYTHON"], str(ROOT / "scripts/audit_objectnav_vlfm_maps.py"),
            "worker", "--export-frontiers"]
    rows, receipts = [], {}
    with subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        for case, source in selected.items():
            scene, trace = source["scene"], source["trace"]
            spec = manifest["cases"][case]
            geometry_path = output / f"{case}.geometry.json"
            geometry = verified_json(geometry_path, spec["geometry_sha256"])
            radio_receipt = output / f"receiver_{scene}/receipt.json"
            radio = json.loads(radio_receipt.read_bytes())
            assert radio["manifest_sha256"] == manifest_sha and radio["commit"] == manifest["commit"]
            timeline = radio["cases"][case]["timeline"]
            frames = np.asarray(trace["positions"])
            assert len(frames) == len(trace["actions"]) + 1
            ap_steps = [item[0] for item in timeline]
            episode = {**episodes[scene]["episodes"][source["source_row"]], "start_position": trace["positions"][0]}
            mesh = ROOT / geometry["navmesh"]
            finder = habitat_sim.PathFinder()
            assert digest(mesh) == spec["mesh_sha256"] and finder.load_nav_mesh(str(mesh))
            floor = spec["floor"]
            rule = SingleFloor(finder, geometry["floors"][floor]["y"], geometry["config"]["floor_tolerance_m"],
                               profile["stop_radius_m"], profile["max_actions"])
            steps = range(0, spec["scored_actions"], STRIDE)
            path = output / f"{case}.map.jsonl.gz"
            # Replay used the official mesh that Habitat loads with the scene, not a rebuilt snapshot.
            native = (ROOT / "data/scene_datasets" / geometry["source_ref"]).with_suffix(".navmesh")
            assert mesh == native
            render_geometry = {k: v for k, v in geometry.items() if k != "navmesh"}
            frame_count, drift = capture.capture_map({"case": case, "decisions": [{"step": s} for s in steps]},
                                                     (geometry_path, render_geometry, {}, None, episode),
                                                     trace, profile, gpu, worker, path)
            cells, cursor, no_ap, accepted = {}, 0, 0, 0
            with PointRSSI(RADIO_PYTHON, geometry_path, radio_env()) as sensor, gzip.open(path, "rt") as stream:
                history = sensor.sample_many(floor, frames[:frame_count].tolist())
                for step in steps:
                    stamp, snapshot = json.loads(next(stream))
                    assert stamp == step
                    options = candidates_at(step, snapshot, frames, episode, rule)
                    if not options:
                        continue
                    latest = bisect_right(ap_steps, step) - 1
                    ap = timeline[latest][1] if latest >= 0 else None
                    if ap is None:
                        no_ap += len(options)
                        continue
                    cursor = observed_prefix(frames, history, cursor, step, cells)
                    xz = np.asarray(options)[:, [0, 2]]
                    features = audited_features(cells, xz, ap, ObservedMap(snapshot), frames[step, [0, 2]])
                    labels = sensor.sample_many(floor, options)
                    for index, ((x, z), detail, truth) in enumerate(zip(xz, features, labels), 1):
                        assert truth is not None and math.isfinite(truth)
                        rows.append(dict(case=case, scene=scene, step=step, candidate=index,
                                         x=x, z=z, truth_dbm=truth, **detail))
                        accepted += 1
                assert not stream.readline()
            receipts[case] = {"frames": frame_count, "pose_drift_m": drift, "scored": accepted,
                              "no_ap": no_ap, "maps_sha256": digest(path), "observation_sha256": digest(radio_receipt)}
            print(case, receipts[case], flush=True)
        pickle.dump(None, worker.stdin, protocol=4)
        worker.stdin.flush()
        if worker.wait() != 0:
            raise RuntimeError("VLFM map worker failed")
    save_rows(output / "features.csv", rows)
    write(output / "protocol.json", {"commit": commit(), "manifest_sha256": manifest_sha, "capture_sha256": CAPTURE_SHA,
          "feature_sha256": digest(output / "features.csv"), "captures": receipts, "gpu": gpu,
          "stride": STRIDE, "cases": len(receipts), "scenes_with_points": sorted({r["scene"] for r in rows})})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "receive", "capture"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene", choices=SCENES)
    parser.add_argument("--gpu", type=int)
    args = parser.parse_args()
    if args.stage == "prepare":
        prepare(args.output)
    elif args.stage == "receive" and args.scene is not None:
        receive(args.output, args.scene)
    elif args.stage == "capture" and args.gpu is not None:
        capture_features(args.output, args.gpu)
    else:
        parser.error("receive requires --scene and capture requires --gpu")
