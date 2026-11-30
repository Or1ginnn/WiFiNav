#!/usr/bin/env python3
"""Run the frozen, scenario-disjoint VLFM route-signal verification on HM3D train."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import mean

import habitat_sim

from objectnav_floor_protocol import ROOT, load_scene
from objectnav_vlfm_baseline import VLFM
from objectnav_vlfm_rssi import CANDIDATES, MAX_VISUAL_GAP, MIN_ROUTE_SAVING_M, SEVERE_DBM
from run_objectnav_eval import VLFM_APEXNAV_PROFILE, execute, simulator, summarize, write
from run_objectnav_navmesh_medium import build_mesh
from run_objectnav_navmesh_pilot import digest, episode_inputs, read, revision, snap
from run_objectnav_sim_compare import scene_inputs
from run_objectnav_vlfm_frontier_risk import RISK_STEP_M, TRACKS, capture
from run_objectnav_vlfm_rssi_diagnostic import MAX_SNAP_M
from run_objectnav_vlfm_rssi_pilot import MODEL_KEYS, SOURCE_HASH, score_scene, source_inputs
from score_objectnav_trace import communication_success, summarize_communication_success


SEED = "wifinav-vlfm-route-risk-independent-v1"
SCENE_COUNT = 4
ROWS_PER_SCENE = 6
SEVERE_LIMIT_M = 2.
RISK_RULE = {"route_step_m": RISK_STEP_M, "severe_dbm": SEVERE_DBM,
             "saving_m": MIN_ROUTE_SAVING_M, "visual_gap": MAX_VISUAL_GAP,
             "max_snap_m": MAX_SNAP_M, "candidate_limit": CANDIDATES}
ELIGIBILITY_ERRORS = ("cannot spawn on this floor at the official horizontal start",
                      "has no certified exact same-floor reference")


def development_inputs():
    previous, tuned = source_inputs()
    scenes = {scene["scene"]: (path, config, scene) for path, config, scene, _ in scene_inputs(previous)
              if scene["scene"] not in tuned}
    if len(scenes) != SCENE_COUNT:
        raise ValueError("Expected four train scenes outside the prior RSSI tuning cohort")
    return previous, sorted(tuned), scenes


def identity(previous, profile):
    model = VLFM.metadata(profile["camera"])
    if (habitat_sim.__version__ != "0.3.0" or digest(VLFM_APEXNAV_PROFILE) != previous["execution_profile_sha256"]
            or any(model[key] != previous[key] for key in MODEL_KEYS)):
        raise ValueError("Frozen VLFM, Habitat or motion profile changed")
    return {"execution_commit": revision(), "profile_sha256": digest(VLFM_APEXNAV_PROFILE),
            "source_metadata_sha256": SOURCE_HASH, "habitat_sim": habitat_sim.__version__,
            "split": "train", "tracks": list(TRACKS), "rule": RISK_RULE,
            "max_continuous_severe_m": SEVERE_LIMIT_M, **model}


def ranked_tasks(tasks, name):
    return sorted(tasks, key=lambda task: sha256(f"{SEED}:{name}:{task['source_row']}".encode()).digest())


def check_tasks(sim, geometry, source, profile, name):
    accepted, excluded = [], []
    for task in ranked_tasks(geometry["tasks"], name):
        row = task["source_row"]
        try:
            episode, rule, views, bounds = episode_inputs(sim.pathfinder, geometry, source, task, profile)
        except ValueError as exc:
            if not any(error in str(exc) for error in ELIGIBILITY_ERRORS):
                raise
            excluded.append({"row": row, "reason": str(exc)})
            continue
        view = None
        for point in views:
            surface = snap(sim.pathfinder, point)
            if (math.dist(point, surface) < rule.radius and rule.executed_pose_on_floor(surface)
                    and rule.is_stop(surface, views)):
                view = surface
                break
        if view is None or rule.is_stop(episode["start_position"], views):
            excluded.append({"row": row, "reason": "STOP probe fails geometry qualification"})
            continue
        route = rule.shortest(episode["start_position"], views).points
        start = episode["start_position"]
        arrived = execute(sim, {**episode, "start_position": view}, rule, task, actions=["stop"])
        premature = execute(sim, episode, rule, task, actions=["stop"])
        if (not rule.score(view, views, bounds, arrived)["success"]
                or rule.score(start, views, bounds, premature)["termination"] != "invalid_stop"):
            raise ValueError(f"Actual Habitat STOP probes disagree with qualified geometry: {name}:{row}")
        accepted.append({**task, "route_xyz": [start, *(point.tolist() for point in route[1:])],
                         "reference_m": bounds[0], "reference_bounds": bounds})
    return accepted, excluded


def prepare(batch, run, tuned, scenes, profile):
    batch.mkdir()
    cases, evidence = {}, {}
    for name, (path, config, scene) in sorted(scenes.items()):
        geometry, source, _ = load_scene(path, scene, config, split="train")
        if geometry["config"]["outage_threshold_dbm"] != SEVERE_DBM:
            raise ValueError("Frozen communication threshold changed")
        geometry["config"]["stop_radius_m"] = profile["stop_radius_m"]
        for floor in geometry["floors"].values():
            floor["candidates"] = [ap for ap in floor["candidates"] if ap["id"] == "AP-01"]
            if len(floor["candidates"]) != 1:
                raise ValueError(f"Missing frozen AP-01 in {name}")
        mesh = batch / f"{name}.navmesh"
        with simulator(geometry, render=False, gpu_device=0, profile=profile) as sim:
            build_mesh(sim, mesh, profile)
            accepted, excluded = check_tasks(sim, geometry, source, profile, name)
        if len(accepted) < ROWS_PER_SCENE:
            raise ValueError(f"Only {len(accepted)} qualified tasks in {name}")
        mesh_key = str(mesh.relative_to(ROOT))
        geometry["navmesh"] = mesh_key
        geometry["source_sha256"][mesh_key] = digest(mesh)
        for task in accepted[:ROWS_PER_SCENE]:
            tag = f"{name}.{task['source_row']}"
            folder = batch / tag
            folder.mkdir()
            target = folder / "geometry.json"
            write(target, {**geometry, "tasks": [task]})
            cases[tag] = {"scene": name, "row": task["source_row"], "category": task["category"],
                          "geometry_sha256": digest(target), "mesh_sha256": geometry["source_sha256"][mesh_key]}
        evidence[name] = {"all_qualified_ranked_rows": [t["source_row"] for t in accepted],
                          "excluded": excluded, "mesh_sha256": geometry["source_sha256"][mesh_key]}
        print(name, len(accepted), "qualified", len(excluded), "excluded", flush=True)
    write(batch / "manifest.json", {**run, "excluded_rssi_tuning_scenes": tuned,
          "selection_seed": SEED, "rows_per_scene": ROWS_PER_SCENE, "source_cohort": "new80",
          "cases": cases, "preflight": evidence})


def case_inputs(batch, tag, case, scenes):
    target = batch / tag / "geometry.json"
    if digest(target) != case["geometry_sha256"]:
        raise ValueError(f"Changed frozen geometry: {tag}")
    geometry = read(target)
    if (geometry["split"] != "train" or not geometry["source_ref"].startswith("hm3d_v0.2/train/")
            or digest(ROOT / geometry["navmesh"]) != case["mesh_sha256"]):
        raise ValueError(f"Changed split or NavMesh: {tag}")
    task, = geometry["tasks"]
    if task["source_row"] != case["row"] or task["category"] != case["category"]:
        raise ValueError(f"Changed frozen task: {tag}")
    path, config, scene = scenes[case["scene"]]
    _, source, _ = load_scene(path, scene, config, split="train")
    episode = {**source["episodes"][case["row"]], "start_position": task["route_xyz"][0]}
    return target, geometry, task, source, episode


def capture_scene(batch, manifest, name, scenes, profile):
    for tag, case in manifest["cases"].items():
        if case["scene"] != name:
            continue
        inputs = case_inputs(batch, tag, case, scenes)
        for track in TRACKS:
            path = batch / tag / f"{track}.json"
            if path.exists():
                existing = read(path)
                if (existing["diagnosis_sha256"] != digest(batch / "manifest.json")
                        or existing["track"] != track or existing["case"] != tag):
                    raise ValueError(f"Unexpected pre-existing result: {path}")
                continue
            print("Starting", tag, track, flush=True)
            capture(batch, tag, case, track, profile, inputs=inputs)


def paired_changes(pairs, measures):
    return {k: {"gains": sum(not a[k] and b[k] for a, b in pairs),
                "losses": sum(a[k] and not b[k] for a, b in pairs)} for k in measures}


def score(batch, manifest, scenes, profile):
    manifest_hash = digest(batch / "manifest.json")
    rows, pairs = [], []
    for tag, case in manifest["cases"].items():
        folder = batch / tag
        inputs = case_inputs(batch, tag, case, scenes)
        captures = [read(folder / f"{track}.json") for track in TRACKS]
        score_scene(folder, case["scene"], captures, TRACKS, manifest_hash, profile, inputs)
        outcomes = []
        for row in captures:
            route = row["communication"]
            if (row["case"] != tag or row["navigation"]["spl"] is None
                    or not route["available"] or (row["track"] == "no_signal" and row["trace"]["radio_events"])):
                raise ValueError(f"Unexpected invalid score or route-risk event: {tag}")
            nav = row["navigation"]
            row["communication_success"] = communication_success(nav, route, SEVERE_LIMIT_M)
            outcomes.append({"case": tag, "scene": row["scene"], "category": row["category"],
                             "navigation_success": bool(nav["success"]), "termination": nav["termination"],
                             "communication_success": row["communication_success"], "spl": nav["spl"],
                             "length_m": nav["length_m"], "severe_m": route["outage_length_m"],
                             "longest_severe_m": route["longest_outage_m"],
                             "weak_m": route["weak_length_m"], "actions": len(row["trace"]["actions"]),
                             "radio_overrides": len(row["trace"]["radio_events"])})
        rows.extend(captures)
        pairs.append(outcomes)
        print(tag, [(o["termination"], o["communication_success"]) for o in outcomes], flush=True)
    summaries = {}
    for index, track in enumerate(TRACKS):
        selected = [r for r in rows if r["track"] == track]
        summaries[track] = {
            **summarize(selected), "communication_success": summarize_communication_success(selected),
            "mean_actions": mean(p[index]["actions"] for p in pairs),
            "radio_overrides": sum(p[index]["radio_overrides"] for p in pairs),
        }
    measures = ("navigation_success", "communication_success")
    changes = paired_changes(pairs, measures)
    shared = [(a,b) for a,b in pairs if a["navigation_success"] and b["navigation_success"]]
    report = {"manifest_sha256": manifest_hash, "tasks": len(pairs), "tracks": summaries,
              "paired_changes": changes,
              "by_scene": {name: paired_changes([(a,b) for a,b in pairs if a["scene"] == name], measures)
                           for name in sorted(scenes)},
              "common_success_tasks": len(shared),
              "common_success_mean_risk_minus_baseline": {
                  key: mean(b[key]-a[key] for a,b in shared) if shared else None
                  for key in ("length_m", "severe_m", "longest_severe_m", "weak_m", "spl")
              },
              "development_gate_passed": (
                  changes["communication_success"]["gains"] > changes["communication_success"]["losses"]
                  and changes["navigation_success"]["gains"] >= changes["navigation_success"]["losses"]),
              "pairs": pairs}
    write(batch / "results.json", rows)
    write(batch / "summary.json", report)
    print(json.dumps({**report, "pairs": len(pairs)}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "capture", "score"))
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--scene")
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents:
        parser.error("Batch must be in project runtime")
    previous, tuned, scenes = development_inputs()
    profile = read(VLFM_APEXNAV_PROFILE)
    run = identity(previous, profile)
    if args.phase == "prepare":
        prepare(batch, run, tuned, scenes, profile)
        return
    manifest = read(batch / "manifest.json")
    if (any(manifest[k] != value for k, value in run.items())
            or manifest["excluded_rssi_tuning_scenes"] != tuned
            or any(sum(c["scene"] == name for c in manifest["cases"].values()) != ROWS_PER_SCENE
                   for name in scenes)
            or len(manifest["cases"]) != SCENE_COUNT * ROWS_PER_SCENE):
        raise ValueError("Frozen trial manifest or execution identity changed")
    if args.phase == "capture":
        if args.scene not in scenes:
            parser.error("Specify a frozen scene for capture")
        capture_scene(batch, manifest, args.scene, scenes, profile)
    else:
        score(batch, manifest, scenes, profile)


if __name__ == "__main__":
    main()
