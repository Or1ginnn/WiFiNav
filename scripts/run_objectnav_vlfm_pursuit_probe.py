#!/usr/bin/env python3
"""Compare same-target pursuit routes and evidence available at the first chase decision."""
import argparse
import math
from pathlib import Path

import habitat_sim
import numpy as np
import quaternion

from build_objectnav_ap_smoke import shortest
from objectnav_floor_protocol import ROOT
from objectnav_rssi_sensor import PointRSSI
from objectnav_vlfm_baseline import VLFM
from objectnav_vlfm_rssi import SEVERE_DBM, SignalFrontiers
from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE, execute, simulator, write
from run_objectnav_navmesh_pilot import digest, read, revision
from run_objectnav_vlfm_rssi_diagnostic import FINGERPRINTS, PARENT, world_xz
from run_objectnav_vlfm_rssi_pilot import MODEL_KEYS, STEPS, radio_env, run_radio, task_rules, verification_inputs
from solve_objectnav_rssi_graph import audit_floor_graph, build_graph, edge_on_floor, navigation_mesh_path, sample_route


SCENE, ROW = "ceJTwFNjqCt", 38798
BASELINE = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_decisions_20261130/results" / f"{SCENE}.json"
BASELINE_SHA = "d24eb7d5b37d71e3337c72b3b1c18d952a056056a970b185caae815265666e1c"
DECISION_STEP = 33  # Zero-based: first observed navigate step in the verified diagnostic.
FINE_STEP = STEPS[0]


def frozen_inputs():
    if habitat_sim.__version__ != "0.3.0" or digest(BASELINE) != BASELINE_SHA:
        raise ValueError("The frozen pursuit source or Habitat-Sim changed")
    if any(digest(PARENT / name) != expected for name, expected in FINGERPRINTS.items()):
        raise ValueError("The source development inputs changed")
    manifest = read(PARENT / "manifest.json")
    profile = read(VLFM_APEXNAV_PROFILE)
    if profile != manifest["profile"]:
        raise ValueError("Pursuit must use the original paired profile")
    data = verification_inputs(PARENT, manifest, SCENE)
    if data[2]["source_row"] != ROW:
        raise ValueError("The selected ObjectNav source row changed")
    return manifest, profile, data


def start_angle(episode):
    x, y, z, w = episode["start_rotation"]
    return float(quaternion.as_rotation_vector(quaternion.quaternion(w, x, y, z))[1])


def capture(output):
    manifest, profile, (path, geometry, task, source, episode) = frozen_inputs()
    model = VLFM.metadata(profile["camera"])
    if any(model[k] != manifest[k] for k in MODEL_KEYS):
        raise ValueError("The original VLFM weights changed")
    output.mkdir(parents=True)
    history = []
    policy = VLFM(camera=profile["camera"], rssi_frontiers=True, rssi_diagnostics=True)
    with simulator(geometry, render=True, gpu_device=0, rgbd=True, profile=profile) as sim, \
            PointRSSI(RADIO_PYTHON, path, radio_env()) as sensor:
        rule, _ = task_rules(sim, geometry, task, source, profile)
        rule.action_budget = DECISION_STEP + 1

        def measure(pose):
            reading = sensor.sample(task["floor"], pose)
            history.append({"position": pose.tolist(), "rssi_dbm": reading})
            return reading

        sim.seed(0)
        try:
            trace = execute(sim, episode, rule, task, policy, mapping=measure, trace_target=True)
        finally:
            policy.close()
    write(output / "capture.json", {"execution_commit": revision(), "scene": SCENE, "source_row": ROW,
                                     "model": model, "profile_sha256": digest(VLFM_APEXNAV_PROFILE),
                                     "diagnostic_trace_sha256": BASELINE_SHA, "trace": trace,
                                     "targets": policy.pointnav_targets, "history": history})
    prefix = read(BASELINE)["trace"]
    if (len(trace["actions"]) != DECISION_STEP + 1 or len(history) != DECISION_STEP + 1 or
            trace["actions"] != prefix["actions"][:DECISION_STEP + 1] or
            trace["positions"] != prefix["positions"][:DECISION_STEP + 2] or
            len(policy.pointnav_targets) != 1 or policy.pointnav_targets[0]["step"] != DECISION_STEP):
        raise ValueError("First pursuit decision did not reproduce the archived prefix")
    print("Reproduced prefix", policy.pointnav_targets[0], flush=True)


def snapshot(output, geometry, task, source, episode, profile, evidence):
    mesh = navigation_mesh_path(geometry)
    if (evidence["execution_commit"] != revision() or evidence["source_row"] != ROW or
            evidence["diagnostic_trace_sha256"] != BASELINE_SHA or
            evidence["profile_sha256"] != digest(VLFM_APEXNAV_PROFILE)):
        raise ValueError("Capture and CPU comparison belong to different runs")
    target, = evidence["targets"]
    history = evidence["history"]
    step = target["step"]
    if step != DECISION_STEP or len(history) != step + 1 or any(
            sample["position"] != evidence["trace"]["positions"][i] for i, sample in enumerate(history)):
        raise ValueError("RSSI history is not aligned to the first pursuit decision")
    original = read(BASELINE)["trace"]
    if (evidence["trace"]["actions"] != original["actions"][:step + 1]
            or evidence["trace"]["positions"] != original["positions"][:step + 2]):
        raise ValueError("The geometry snapshot must use the reproduced prefix")
    start = history[-1]["position"]
    angle = start_angle(episode)
    origin = episode["start_position"]
    if math.dist(world_xz(target["robot_xy"], origin, angle), (start[0], start[2])) > 1e-4:
        raise ValueError("PointNav and observer frames differ")
    x, z = world_xz(target["target_xy"], origin, angle)
    with simulator(geometry, render=False, gpu_device=0, profile=profile) as sim:
        rule, views = task_rules(sim, geometry, task, source, profile)
        raw = np.asarray([x, start[1], z], dtype=np.float32)
        stop = sim.pathfinder.snap_point(raw)
        offset = math.hypot(stop[0] - x, stop[2] - z)
        if (not rule.executed_pose_on_floor(stop) or not offset < target["stop_radius_m"]
                or not rule.executed_pose_on_floor(start)):
            raise ValueError("The estimated PointNav target has no certified nearby same-floor projection")
        direct = shortest(sim.pathfinder, start, stop, rule.floor, rule.tolerance)
        if direct is None or not rule.on_floor(direct.tolist()):
            raise ValueError("The projected pursuit target has no certified native reference")
        destination = direct[-1].tolist()
        snapshot = {"step": step, "start": start, "raw_target_xz": [x, z], "destination": destination,
                    "target_projection_offset_m": offset, "pointnav_stop_radius_m": target["stop_radius_m"],
                    "valid_objectnav_stop": bool(rule.is_stop(destination, views)),
                    "mesh_sha256": digest(mesh)}
    write(output / "snapshot.json", snapshot)
    fixed = {**geometry, "floors": {task["floor"]: geometry["floors"][task["floor"]]},
             "tasks": [{**task, "route_xyz": direct.tolist(),
                        "reference_m": sum(math.dist(a, b) for a, b in zip(direct, direct[1:]))}]}
    return snapshot, fixed


def observed_risk(points, history, origin, angle):
    memory = SignalFrontiers()
    c, s = math.cos(angle), math.sin(angle)

    def xy(p):
        dx, dz = p[0] - origin[0], p[2] - origin[2]
        return (-s * dx - c * dz, -c * dx + s * dz)

    for sample in history:
        memory.observe(xy(sample["position"]), sample["rssi_dbm"])
    values = [memory.estimate(xy(p)) for p in points]
    known = unknown = severe = 0.
    first_unsupported = None
    for a, b, v0, v1 in zip(points, points[1:], values, values[1:]):
        length = math.dist(a, b)
        if v0 is None or v1 is None:
            if first_unsupported is None:
                first_unsupported = known + unknown
            unknown += length
        else:
            known += length
            if (v0 + v1) / 2 < SEVERE_DBM:
                severe += length
    return {"known_m": known, "unknown_m": unknown, "first_unsupported_m": first_unsupported,
            "observed_cells": len(memory.cells), "supported_severe_m": severe,
            "possible_severe_m": [severe, severe + unknown]}


def compare(output):
    _, profile, (_, geometry, task, source, episode) = frozen_inputs()
    evidence = read(output / "capture.json")
    decision, fixed = snapshot(output, geometry, task, source, episode, profile, evidence)
    geom_path = output / "geometry.json"
    write(geom_path, fixed)
    graph = audit_floor_graph(fixed, build_graph(fixed))
    graph.update(geometry_sha256=digest(geom_path), execution_commit=revision())
    graph_path = output / "graph.json"
    write(graph_path, graph)
    candidates = {"shortest": fixed["tasks"][0]["route_xyz"]}
    model_checks = {}
    for index, step in enumerate(STEPS):
        reference_path = output / f"reference{index}.json"
        run_radio("solve_objectnav_rssi_graph.py", "--geometry", geom_path, "--graph", graph_path,
                  "--rssi-step-m", step, "--verify-optimum", "--output", reference_path)
        ref = read(reference_path)["tasks"][str(ROW)]["AP-01"]
        candidates[f"rssi_{step:g}"] = ref["route_xyz"]
        model_checks[f"{step:g}"] = {k: ref[k] for k in ("objective_um", "baseline_objective_um")}

    finder = habitat_sim.PathFinder()
    if not finder.load_nav_mesh(str(navigation_mesh_path(fixed))):
        raise ValueError("Unable to reopen the pinned mesh")
    floor_y = fixed["floors"][task["floor"]]["y"]
    for route in candidates.values():
        if (math.dist(route[0], decision["start"]) > 1e-4 or
                math.dist(route[-1], decision["destination"]) > 1e-4 or
                not edge_on_floor(route, lambda p: finder.snap_point(np.asarray(p, dtype=np.float32)),
                                  floor_y, fixed["config"]["floor_tolerance_m"], step_m=.0046875)):
            raise ValueError("Candidate failed fixed-endpoint or same-floor certification")
        for a, b in zip(route, route[1:]):
            native = shortest(finder, a, b, floor_y, fixed["config"]["floor_tolerance_m"])
            if native is None or sum(math.dist(x, y) for x, y in zip(native, native[1:])) - math.dist(a, b) > .025:
                raise ValueError("Candidate contains a non-traversable subsegment")

    paths = [{"track": name, "trace": {"source_row": ROW, "positions": route}}
             for name, route in candidates.items()]
    paths_file, scored_file = output / "routes.json", output / "routes.scored.json"
    write(paths_file, paths)
    run_radio("score_objectnav_trace.py", "--geometry", geom_path, "--navigation", paths_file,
              "--rssi-step-m", FINE_STEP, "--output", scored_file)
    radio = {row["track"]: row["communication"] for row in read(scored_file)}
    if radio.keys() != candidates.keys() or any(not p["available"] for p in radio.values()):
        raise ValueError("Candidate communication replay is incomplete")
    result = {}
    for name, route in candidates.items():
        observed = observed_risk(sample_route(route, FINE_STEP), evidence["history"],
                                 episode["start_position"], start_angle(episode))
        result[name] = {k: radio[name][k] for k in
                        ("length_m", "weak_length_m", "outage_length_m", "longest_outage_m")}
        result[name]["observed"] = observed
    main_range = result["shortest"]["observed"]["possible_severe_m"]
    for name, metrics in result.items():
        lower, upper = metrics["observed"]["possible_severe_m"]
        metrics["historically_distinguishable_from_shortest"] = upper < main_range[0] or lower > main_range[1]
    summary = {"snapshot": decision, "capture_sha256": digest(output / "capture.json"),
               "history_samples": len(evidence["history"]), "comparison_step_m": FINE_STEP,
               "optimization_checks": model_checks, "routes": result}
    write(output / "summary.json", summary)
    print(summary, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("capture", "compare"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / "runtime" not in output.parents:
        parser.error("--output must be under project runtime")
    if args.phase == "capture":
        capture(output)
    else:
        compare(output)


if __name__ == "__main__":
    main()
