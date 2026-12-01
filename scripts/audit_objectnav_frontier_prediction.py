#!/usr/bin/env python3
"""Replay the archived frontier cohort and score two RSSI predictors at each candidate."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import statistics
import subprocess

import numpy as np

from audit_objectnav_vlfm_maps import MAP_PINS, ROOT, SOURCE, verified_json
from objectnav_frontier_rssi import DISTANCE_SCALE_M, NEIGHBORS, OBSTACLE_WEIGHT, UNKNOWN_FRACTION_WEIGHT

ARCHIVE = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_prediction_20261130"
THRESHOLD_DBM = -75.
SCENES = {
    "GsQBY83r3hb": "b84bf6a3c458bf7b27c4167151f67d33cc7e49bdda34502d9d71fade565bf9ea",
    "U3oQjwTuMX8": "c2aa4cc2ae86a1ea6949561624f4abc1dec80cbb0bbfc8da27d3d9a182245ecb",
    "ggNAcMh8JPT": "d834f7d36af445d39dd3bf4205cb9b54f5b1c14a08bbc73def65c491fc6571f5",
    "qk9eeNeR4vw": "bfb9ba3ef60b59108977f7201844e08aa19b41f48d572ac1ae934c30141d4933",
}
METHODS = ("history_dbm", "local_map_dbm")


def write(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        file.write("\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def commit():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def frozen_inputs():
    from run_objectnav_eval import VLFM_APEXNAV_PROFILE
    from run_objectnav_vlfm_rssi_prediction import PINS

    frozen = {name: verified_json(SOURCE / name, pin) for name, pin in PINS.items()}
    manifest = frozen["manifest.json"]
    baseline = {r["case"]: r for r in frozen["results.json"] if r["track"] == "no_signal"}
    profile = verified_json(VLFM_APEXNAV_PROFILE, manifest["profile_sha256"])
    return manifest, baseline, profile


def prepare_task(inputs, trace, expected, profile, radio):
    import habitat_sim

    from run_objectnav_vlfm_rssi_prediction import (
        SingleFloor, episode_frame, navigation_mesh_path, observed_prefix, path_options, world_xz,
    )

    _, geometry, task, _, episode = inputs
    finder = habitat_sim.PathFinder()
    if not finder.load_nav_mesh(str(navigation_mesh_path(geometry))):
        raise ValueError("Frozen NavMesh was not loaded")
    floor = task["floor"]
    rule = SingleFloor(finder, geometry["floors"][floor]["y"], geometry["config"]["floor_tolerance_m"],
                       profile["stop_radius_m"], profile["max_actions"])
    origin, angle = episode_frame(episode)
    frames = np.asarray(trace["trace"]["positions"][:trace["navigation"]["scored_actions"] + 1])
    by_step = {r["step"]: r for r in expected["records"]}
    prepared = []
    for decision in trace["frontier_decisions"]:
        step = decision["step"]
        if step >= trace["navigation"]["scored_actions"]:
            continue
        options = path_options(rule, frames[step], origin, angle, decision)
        if bool(options) != (step in by_step):
            raise ValueError(f"Candidate membership drift at {expected['case']}/{step}")
        if not options:
            continue
        labels = by_step[step]["truth"]
        if len(options) != len(labels):
            raise ValueError(f"Candidate count drift at {expected['case']}/{step}")
        candidates = []
        for (xy, route), label in zip(options, labels):
            raw = world_xz(xy, origin, angle)
            endpoint = route[-1]
            candidates.append({
                "frontier_xz": raw, "endpoint_xyz": endpoint.tolist(),
                "snap_distance_m": math.dist(raw, endpoint[[0, 2]]),
                "truth_dbm": label["endpoint_dbm"],
            })
        prepared.append({"step": step, "candidates": candidates, "observed_cells": by_step[step]["observed_cells"]})
    if [r["step"] for r in prepared] != list(by_step):
        raise ValueError(f"Changed chronological decision sequence: {expected['case']}")
    if not prepared:
        return [], []
    last = prepared[-1]["step"]
    samples = radio.sample_many(floor, frames[:last + 1].tolist())
    endpoints = [c for r in prepared for c in r["candidates"]]
    checks = radio.sample_many(floor, [c["endpoint_xyz"] for c in endpoints])
    if checks != [c["truth_dbm"] for c in endpoints]:
        raise ValueError(f"Frozen frontier endpoint values changed: {expected['case']}")
    cells, cursor = {}, 0
    for row in prepared:
        cursor = observed_prefix(frames, samples, cursor, row["step"], cells)
        if len(cells) != row["observed_cells"]:
            raise ValueError(f"Frozen RSSI sample count changed: {expected['case']}/{row['step']}")
    return samples, prepared


def prepare(scene, output):
    from objectnav_rssi_sensor import PointRSSI
    from run_objectnav_eval import RADIO_PYTHON
    from run_objectnav_vlfm_rssi_holdout import case_inputs, development_inputs
    from run_objectnav_vlfm_rssi_pilot import radio_env

    manifest, baseline, profile = frozen_inputs()
    _, _, scenes = development_inputs()
    expected = verified_json(ARCHIVE / f"{scene}.json", SCENES[scene])
    tasks = []
    exemplar = SOURCE / expected[0]["case"] / "geometry.json"
    with PointRSSI(RADIO_PYTHON, exemplar, radio_env()) as radio:
        reference = verified_json(exemplar, manifest["cases"][expected[0]["case"]]["geometry_sha256"])
        for row in expected:
            key = row["case"]
            item = manifest["cases"][key]
            inputs = case_inputs(SOURCE, key, item, scenes)
            _, geometry, task, _, _ = inputs
            if (geometry["config"] != reference["config"]
                    or geometry["floors"][task["floor"]]["candidates"] != reference["floors"][task["floor"]]["candidates"]):
                raise ValueError(f"Radio layout drift within {scene}")
            samples, decisions = prepare_task(inputs, baseline[key], row, profile, radio)
            tasks.append({"case": key, "scene": scene, "floor": task["floor"], "category": item["category"],
                          "source_row": task["source_row"], "samples_dbm": samples, "decisions": decisions})
            print(key, "prepared", len(decisions), flush=True)
    write(output, {"scene": scene, "archive_sha256": SCENES[scene], "execution_commit": commit(),
                   "profile_sha256": manifest["profile_sha256"], "policy_revision": manifest["policy_revision"],
                   "model_receipt_sha256": manifest["model_receipt_sha256"],
                   "pointnav_sha256": manifest["pointnav_sha256"], "tasks": tasks})


def replay(dataset, output, gpu, *, inspection=None):
    """Replay one prepared scene or a hash-verified archived task and decision."""
    import habitat_sim
    import quaternion

    from objectnav_vlfm_baseline import normalize_depth
    from run_objectnav_eval import reset, simulator
    from run_objectnav_vlfm_rssi_holdout import case_inputs, development_inputs

    if habitat_sim.__version__ != "0.3.0":
        raise ValueError("Expected Habitat-Sim 0.3.0")
    prepared = json.loads(dataset.read_bytes())
    source_commit = commit() if inspection is None else inspection["execution_commit"]
    if prepared["archive_sha256"] != SCENES[prepared["scene"]] or prepared["execution_commit"] != source_commit:
        raise ValueError("Prepared cohort and code are incompatible")
    input_tasks = prepared["tasks"]
    if inspection is not None:
        if digest(dataset) != inspection["dataset_sha256"]:
            raise ValueError("Inspection requires a frozen scene input")
        task, = [t for t in input_tasks if t["case"] == inspection["case"]]
        decision, = [d for d in task["decisions"] if d["step"] == inspection["step"]]
        input_tasks = [{**task, "decisions": [decision]}]
    manifest, baseline, profile = frozen_inputs()
    _, _, scenes = development_inputs()
    camera = profile["camera"]
    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"], "CUDA_VISIBLE_DEVICES": "",
           "PYTHONDONTWRITEBYTECODE": "1"}
    worker_args = [os.environ["WIFINAV_VLFM_PYTHON"], str(ROOT / "scripts/audit_objectnav_vlfm_maps.py"), "worker"]
    result_tasks = []
    with subprocess.Popen(worker_args, stdout=subprocess.PIPE, stdin=subprocess.PIPE, env=env) as worker:
        for record in input_tasks:
            key = record["case"]
            decisions = {r["step"]: r for r in record["decisions"]}
            report = {k: record[k] for k in ("case", "scene", "floor", "category", "source_row")}
            report.update(frames=0, decisions=[], max_pose_error_m=0.)
            if decisions:
                _, geometry, _, _, episode = case_inputs(SOURCE, key, manifest["cases"][key], scenes)
                trace = baseline[key]["trace"]
                last = max(decisions)
                with simulator(geometry, render=True, gpu_device=gpu, rgbd=True, profile=profile) as sim:
                    reset(sim, episode)
                    initial = sim.get_agent(0).get_state()
                    heading = float(quaternion.as_rotation_vector(initial.rotation)[1])
                    pickle.dump({"last": last, "camera": camera, "heading": heading,
                                 "start_xz": initial.position[[0, 2]].tolist(), "frontier": True,
                                 "include_support": inspection is not None},
                                worker.stdin, protocol=4)
                    observations = sim.get_sensor_observations()
                    for step in range(last + 1):
                        if step:
                            observations = sim.step(trace["actions"][step - 1])
                        state = sim.get_agent(0).get_state()
                        error = math.dist(state.position, trace["positions"][step])
                        if error > 1e-4:
                            raise ValueError(f"Unexpected replay pose at {key}/{step}: {error}")
                        report["max_pose_error_m"] = max(report["max_pose_error_m"], error)
                        theta = float(quaternion.as_rotation_vector(state.rotation * initial.rotation.inverse())[1])
                        dx, _, dz = state.position - initial.position
                        x = math.cos(heading)*dx - math.sin(heading)*dz
                        z = math.sin(heading)*dx + math.cos(heading)*dz
                        depth = np.asarray(observations["depth"], dtype=np.float32)
                        norm = normalize_depth(depth, camera["depth_min_m"], camera["depth_max_m"])
                        decision = decisions.get(step)
                        queries = None if decision is None else [c["frontier_xz"] for c in decision["candidates"]]
                        rssi = record["samples_dbm"][step]
                        if rssi is None:
                            raise ValueError(f"RSSI reading missing on replay: {key}/{step}")
                        pickle.dump((step, depth.tobytes(), norm.tobytes(), x, z, theta,
                                     state.position[[0, 2]].tolist(), rssi, queries), worker.stdin, protocol=4)
                        worker.stdin.flush()
                        if decision is not None:
                            label, values = pickle.load(worker.stdout)
                            if label != step or values["observed_cells"] != decision["observed_cells"]:
                                raise ValueError(f"Mapper observation window drift at {key}/{step}")
                            if len(decision["candidates"]) != len(values["predictions"]):
                                raise ValueError(f"Prediction count drift at {key}/{step}")
                            candidates = [{**row, **forecast} for row, forecast in
                                          zip(decision["candidates"], values["predictions"])]
                            report["decisions"].append({"step": step, "candidates": candidates,
                                                        "observed_cells": values["observed_cells"]})
                report["frames"] = last + 1
            result_tasks.append(report)
            print(key, report["frames"], "frames,", len(report["decisions"]), "decisions", flush=True)
        pickle.dump(None, worker.stdin, protocol=4)
        worker.stdin.flush()
        if worker.wait() != 0:
            raise RuntimeError("VLFM mapper exited unsuccessfully")
    write(output, {"scene": prepared["scene"], "archive_sha256": prepared["archive_sha256"],
                   "dataset_sha256": digest(dataset), "execution_commit": commit(), "upstream_files": MAP_PINS,
                   "source": {k: prepared[k] for k in ("profile_sha256","policy_revision","model_receipt_sha256",
                                                       "pointnav_sha256")}, "tasks": result_tasks})


def metrics(rows):
    weak = [c for c in rows if c["truth_dbm"] < THRESHOLD_DBM]
    safe = [c for c in rows if c["truth_dbm"] >= THRESHOLD_DBM]
    scores = {}
    for m in METHODS:
        errors = [abs(c[m] - c["truth_dbm"]) for c in rows]
        scores[m] = {
            "predicted": len(errors), "mae_db": statistics.mean(errors), "p90_db": float(np.quantile(errors,.9)),
            "false_safe": sum(c[m] >= THRESHOLD_DBM for c in weak),
            "false_weak": sum(c[m] < THRESHOLD_DBM for c in safe),
        }
    history_missed = [c for c in weak if c["history_dbm"] >= THRESHOLD_DBM]
    local_missed = [c for c in weak if c["local_map_dbm"] >= THRESHOLD_DBM]
    return {"points": len(rows), "true_weak": len(weak), "true_safe": len(safe), "methods": scores,
            "rescued_weak": sum(c["local_map_dbm"] < THRESHOLD_DBM for c in history_missed),
            "new_false_safe": sum(c["history_dbm"] < THRESHOLD_DBM for c in local_missed)}


def report(directory, output):
    parts = [json.loads((directory / f"{name}.json").read_bytes()) for name in SCENES]
    if any(p["execution_commit"] != commit() or p["archive_sha256"] != SCENES[p["scene"]] for p in parts):
        raise ValueError("An unpinned scene report was supplied")
    tasks = [task for p in parts for task in p["tasks"]]
    decisions = [d for t in tasks for d in t["decisions"]]
    rows = [c for d in decisions for c in d["candidates"]]
    if (len(tasks), sum(bool(t["decisions"]) for t in tasks), len(decisions), len(rows)) != (24,21,2054,5522):
        raise ValueError("Frozen archive totals do not match")
    per_scene = {p["scene"]: metrics([c for t in p["tasks"] for d in t["decisions"] for c in d["candidates"]])
                 for p in parts}
    write(output, {"execution_commit": commit(),"archive_sha256": SCENES,"source":parts[0]["source"],
                   "threshold_dbm": THRESHOLD_DBM,"settings": {"neighbors":NEIGHBORS,
                     "distance_scale_m":DISTANCE_SCALE_M, "obstacle_weight":OBSTACLE_WEIGHT,
                     "unknown_fraction_weight":UNKNOWN_FRACTION_WEIGHT}, "task_count":len(tasks),
                   "decision_count":len(decisions),"frames":sum(t["frames"] for t in tasks),
                   "summary":metrics(rows),"per_scene":per_scene,"tasks":tasks})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    jobs = parser.add_subparsers(dest="mode", required=True)
    stage = jobs.add_parser("prepare")
    stage.add_argument("scene", choices=SCENES)
    stage.add_argument("output", type=Path)
    stage = jobs.add_parser("replay")
    stage.add_argument("dataset", type=Path)
    stage.add_argument("output", type=Path)
    stage.add_argument("--gpu", type=int, default=0)
    stage = jobs.add_parser("report")
    stage.add_argument("directory", type=Path)
    stage.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.mode == "prepare":
        prepare(args.scene,args.output)
    elif args.mode == "replay":
        replay(args.dataset,args.output,args.gpu)
    else:
        report(args.directory,args.output)
