#!/usr/bin/env python3
"""Check final VLFM exploration choices with simulated route-risk measurements."""
import argparse
import json
import math
from pathlib import Path
import re

import habitat_sim
import numpy as np
import quaternion

from export_ap_review_topdown import topdown_slice
from objectnav_floor_protocol import ROOT, load_scene
from objectnav_rssi_sensor import PointRSSI
from objectnav_vlfm_baseline import POLICY_ACTIONS, VLFM
from objectnav_vlfm_rssi import CANDIDATES, MAX_VISUAL_GAP, MIN_ROUTE_SAVING_M, SEVERE_DBM
from run_objectnav_eval import RADIO_PYTHON, execute, simulator, write
from run_objectnav_navmesh_medium import frozen_references
from run_objectnav_navmesh_pilot import digest, read, revision
from run_objectnav_vlfm_frontier_oracle import PARENT, identity as parent_identity
from run_objectnav_vlfm_rssi_diagnostic import MAX_SNAP_M, world_xz
from run_objectnav_vlfm_rssi_pilot import SOURCE, radio_env, scene_geometry, score_scene, source_inputs, task_rules
from solve_objectnav_rssi_graph import navigation_mesh_path, sample_route


ARCHIVE = SOURCE.parent
ARCHIVE_HASHES = {"results/results.json": "d5ed67c090297000e48f0e25762ab6676a8fb600cbd90d3add9302caf4dab191",
                  "radio_replay.json": "cb38956d82c2308b376a452263b15b4df1171369466516ff14b4ad05ae954a3a"}
PREVIOUS = ROOT / "runtime/diagnostics/objectnav_vlfm_frontier_oracle_20261130/results"
PREVIOUS_HASH = "3f216d3c1ea10bba9e24fef9ec5a1613ac4e9ba2caf3168e714186255c89ce2c"
REGRESSION = ("4vwGX7U38Ux", 30904)
TRACKS = ("no_signal", "frontier_risk")
RISK_STEP_M = .0375


def select_example():
    if any(digest(ARCHIVE / path) != checksum for path, checksum in ARCHIVE_HASHES.items()):
        raise ValueError("Archived train trajectories or signal replay changed")
    archived = read(ARCHIVE / "results/results.json")
    radio = {(r["scene"], r["source_row"]): r["communication"] for r in read(ARCHIVE / "radio_replay.json")["results"]}
    eligible, log_hashes = [], {}
    for scene in sorted({row["scene"] for row in archived}):
        log = ARCHIVE / f"{scene}.log"
        log_hashes[log.name] = digest(log)
        records = re.findall(r"^Step: (\d+) \| Mode: (\w+) \| Action: (\d+)$", log.read_text(), re.M)
        episodes = []
        for step, mode, action in records:
            if step == "0":
                episodes.append([])
            episodes[-1].append((int(step), mode, POLICY_ACTIONS[int(action)]))
        scene_rows = [row for row in archived if row["scene"] == scene]
        if len(scene_rows) != len(episodes):
            raise ValueError(f"Cannot align archived episodes and modes for {scene}")
        for row, steps in zip(scene_rows, episodes):
            nav, trace = row["navigation"], row["trace"]
            if list(enumerate(trace["actions"])) != [(step, action) for step, _, action in steps]:
                raise ValueError("Archived exploration mode log does not match the action trace")
            comm = radio[(scene, row["source_row"])]
            if not (nav["success"] and comm["available"]):
                continue
            distance, severe = 0., 0.
            for i, (_, mode, _) in enumerate(steps[:nav["scored_actions"]]):
                end = distance + math.dist(*trace["positions"][i:i+2])
                if mode == "explore":
                    severe += sum(max(0., min(end, b)-max(distance, a)) for a, b in comm["outage_intervals_m"])
                distance = end
            if severe >= MIN_ROUTE_SAVING_M:
                eligible.append({"scene": scene, "row": row["source_row"], "category": row["category"],
                                 "archived_exploration_severe_m": severe,
                                 "archived_total_severe_m": comm["outage_length_m"]})
    ranked = sorted(eligible, key=lambda c: (-c["archived_exploration_severe_m"], c["scene"], c["row"]))
    if not ranked:
        raise ValueError("No successful baseline trace has recorded severe exposure during exploration")
    return ranked, log_hashes


def prepare(batch, parent, identity, additional):
    ranked, logs = select_example()
    if digest(PREVIOUS / "results.json") != PREVIOUS_HASH:
        raise ValueError("The previous candidate-point contrast changed")
    if additional:
        cases = {f"weak_example_{rank}": dict(ranked[rank-1]) for rank in (2, 3)}
    else:
        cases = {"weak_example": dict(ranked[0]), "regression": {"scene": REGRESSION[0], "row": REGRESSION[1]}}
    batch.mkdir(parents=True)
    frozen, inputs = source_inputs()
    for tag, case in cases.items():
        name, number = case["scene"], case["row"]
        path, config, scene = inputs[name]
        full, source, _ = load_scene(path, scene, config, split="train")
        _, geometry = scene_geometry(PARENT, parent, name)
        task, = (t for t in full["tasks"] if t["source_row"] == number)
        refs = frozen_references(habitat_sim.PathFinder(), SOURCE, frozen, name, full, source, parent["profile"])
        _, _, episode, rule, views, bounds = next(r for r in refs if r[0] == number)
        reference = rule.shortest(episode["start_position"], views)
        if reference is None or not rule.on_floor(reference.points):
            raise ValueError("No certified same-floor reference")
        route = np.asarray(reference.points).tolist()
        route[0] = episode["start_position"]
        geometry["tasks"] = [{**task, "route_xyz": route, "reference_bounds": bounds}]
        folder = batch / tag
        folder.mkdir()
        write(folder / "geometry.json", geometry)
        case["geometry_sha256"] = digest(folder / "geometry.json")
    write(batch / "manifest.json", {**identity, "cases": cases, "tracks": list(TRACKS),
          "archive_sha256": ARCHIVE_HASHES, "mode_logs_sha256": logs, "eligible": ranked,
          "previous_results_sha256": PREVIOUS_HASH,
          "rule": {"route_step_m": RISK_STEP_M, "severe_dbm": SEVERE_DBM, "saving_m": MIN_ROUTE_SAVING_M,
                   "visual_gap": MAX_VISUAL_GAP, "max_snap_m": MAX_SNAP_M, "candidate_limit": CANDIDATES}})
    print(json.dumps(cases), flush=True)


def case_inputs(batch, tag, case):
    path = batch / tag / "geometry.json"
    if digest(path) != case["geometry_sha256"]:
        raise ValueError("Frozen geometry changed")
    geometry = read(path)
    task, = geometry["tasks"]
    _, inputs = source_inputs()
    source_path, config, scene = inputs[case["scene"]]
    _, source, _ = load_scene(source_path, scene, config, split="train")
    episode = {**source["episodes"][case["row"]], "start_position": task["route_xyz"][0]}
    return path, geometry, task, source, episode


def episode_frame(episode):
    x, y, z, w = episode["start_rotation"]
    angle = float(quaternion.as_rotation_vector(quaternion.quaternion(w, x, y, z))[1])
    return episode["start_position"], angle


class RouteRisk:
    def __init__(self, rule, sensor, floor, episode):
        self.rule, self.sensor, self.floor = rule, sensor, floor
        self.start, self.angle = episode_frame(episode)

    def query(self, position, robot_xy, points):
        if not 2 <= len(points) <= CANDIDATES+1:
            raise ValueError("Only the selected point and the eligible visual candidates may be queried")
        if math.dist(world_xz(robot_xy, self.start, self.angle), (position[0], position[2])) > .0001:
            raise ValueError("VLFM and Habitat disagree on the current position")
        return [self.assess(position, point) for point in points]

    def assess(self, position, point):
        x, z = world_xz(point, self.start, self.angle)
        snapped = self.rule.finder.snap_point(np.asarray((x, position[1], z), dtype=np.float32))
        if not np.isfinite(snapped).all() or math.hypot(snapped[0]-x, snapped[2]-z) > MAX_SNAP_M:
            return None
        route = self.rule.shortest(position, [snapped])
        if route is None or not self.rule.on_floor(route.points):
            return None
        samples = np.asarray(sample_route(route.points, RISK_STEP_M))
        readings = self.sensor.sample_many(self.floor, samples.tolist())
        if any(value is None for value in readings):
            return None
        lengths = np.linalg.norm(np.diff(samples, axis=0), axis=1)
        severe = sum(length for a, b, length in zip(readings, readings[1:], lengths) if (a+b)/2 < SEVERE_DBM)
        return {"severe_m": float(severe), "length_m": float(lengths.sum()), "endpoint_dbm": readings[-1]}


def capture(batch, tag, case, track, profile, *, inputs=None):
    if inputs is None:
        inputs = case_inputs(batch, tag, case)
    path, geometry, task, source, episode = inputs
    with simulator(geometry, render=True, gpu_device=0, rgbd=True, profile=profile) as sim, \
            PointRSSI(RADIO_PYTHON, path, radio_env()) as sensor:
        rule, views = task_rules(sim, geometry, task, source, profile)
        oracle = RouteRisk(rule, sensor, task["floor"], episode)

        def query(robot_xy, points):
            return oracle.query(sim.get_agent(0).get_state().position, robot_xy, points)

        policy = VLFM(camera=profile["camera"], rssi_diagnostics=True,
                      frontier_risk=query if track == "frontier_risk" else None)
        sim.seed(0)
        try:
            trace = execute(sim, episode, rule, task, policy, trace_target=True)
        finally:
            policy.close()
        trace["radio_events"] = policy.radio_events
        nav = rule.score(episode["start_position"], views, task["reference_bounds"], trace)
        row = {"scene": case["scene"], "track": track, "category": task["category"], "case": tag,
               "diagnosis_sha256": digest(batch / "manifest.json"), "navigation": nav, "trace": trace,
               "frontier_decisions": policy.radio_decisions}
        target = batch / tag / f"{track}.json"
        partial = target.with_suffix(".partial")
        write(partial, row)
        partial.rename(target)
        print(tag, track, nav["termination"], len(trace["actions"]), len(policy.radio_events), flush=True)


def score(batch, manifest, profile):
    rows, maps, previous = [], {}, read(PREVIOUS / "results.json")
    for tag, case in manifest["cases"].items():
        folder, name = batch / tag, case["scene"]
        inputs = case_inputs(batch, tag, case)
        _, geometry, task, _, episode = inputs
        tracks = [read(folder / f"{track}.json") for track in TRACKS]
        score_scene(folder, name, tracks, TRACKS, digest(batch / "manifest.json"), profile, inputs)
        if tag == "regression":
            comparison, = (r for r in previous if r["scene"] == name and r["track"] == "frontier_oracle")
            tracks.insert(1, {**comparison, "case": tag})
        rows.extend(tracks)
        mesh = navigation_mesh_path(geometry)
        finder = habitat_sim.PathFinder()
        if not finder.load_nav_mesh(str(mesh)):
            raise ValueError("Could not reopen frozen mesh")
        topdown, _ = topdown_slice(finder, geometry["floors"][task["floor"]]["y"],
                                   geometry["config"]["floor_tolerance_m"])
        baseline_actions, risk_actions = (row["trace"]["actions"] for row in (tracks[0], tracks[-1]))
        common = next((i for i, (a, b) in enumerate(zip(baseline_actions, risk_actions)) if a != b),
                      min(len(baseline_actions), len(risk_actions)))
        event = next((e for e in tracks[-1]["trace"]["radio_events"] if e["step"] <= common), None)
        if event is not None:
            start, angle = episode_frame(episode)
            event = dict(event, **{f"{key}_xz": world_xz(event[f"{key}_xy"], start, angle)
                                   for key in ("original", "promoted")})
        maps[tag] = {"topdown": topdown, "navmesh_sha256": digest(mesh), "first_common_override": event,
                     "shared_action_prefix": common}
        print(tag, [(r["track"], r["navigation"]["termination"], r["communication"]["outage_length_m"])
                    for r in tracks], flush=True)
    write(batch / "results.json", rows)
    write(batch / "maps.json", maps)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "capture", "score"))
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--case")
    parser.add_argument("--additional", action="store_true", help="Prepare baseline exposure ranks two and three")
    parser.add_argument("--track", choices=TRACKS)
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents:
        parser.error("Batch must be inside project runtime")
    if args.additional and args.phase != "prepare":
        parser.error("--additional applies only when preparing a new batch")
    parent, run = parent_identity()
    if args.phase == "prepare":
        prepare(batch, parent, run, args.additional)
    else:
        manifest = read(batch / "manifest.json")
        if manifest["execution_commit"] != run["execution_commit"] or any(manifest[k] != run[k]
                for k in ("policy_revision", "profile_sha256", "model_receipt_sha256", "pointnav_sha256")):
            raise ValueError("Execution or model identity changed")
        if args.phase == "capture":
            if args.case not in manifest["cases"] or not args.track:
                parser.error("Specify a frozen --case and --track for capture")
            if args.track == "frontier_risk" and not (batch / args.case / "no_signal.json").is_file():
                raise ValueError("Complete baseline before activating route risk")
            capture(batch, args.case, manifest["cases"][args.case], args.track, parent["profile"])
        else:
            score(batch, manifest, parent["profile"])


if __name__ == "__main__":
    main()
