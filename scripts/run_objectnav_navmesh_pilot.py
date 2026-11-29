#!/usr/bin/env python3
"""Compare vertical NavMesh resolution on a fixed HM3D v2 train pilot."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess

import habitat_sim
import numpy as np

from objectnav_floor_protocol import ROOT, SingleFloor, load_scene
from objectnav_vlfm_baseline import VLFM
from run_objectnav_eval import VLFM_OFFICIAL_PROFILE, execute, simulator, write
from run_objectnav_sim_compare import scene_inputs


PREVIOUS = ROOT / "runtime/diagnostics/objectnav_vlfm_20261129_version100"
SCENES = {
    # All eight original rows in the scene containing the diagnosed STOP.
    "ggNAcMh8JPT": (43586, 8362, 19368, 44220, 9085, 25412, 240, 34611),
    # Controls whose official starts already align on both resolutions.
    "hWDDQnSDMXb": (12320, 46717),
}
CELLS = {"ch20": .20, "ch05": .05}
START_XZ_TOLERANCE_M = .002


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def revision():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def mesh_settings(settings):
    return {name: getattr(settings, name) for name in dir(settings)
            if not name.startswith("_") and not callable(getattr(settings, name))}


def inputs(frozen, names):
    for path, config, scene, _ in scene_inputs(frozen):
        name = scene["scene"]
        if name not in names:
            continue
        geometry, source, _ = load_scene(path, scene, config, split="train")
        tasks = {task["source_row"]: task for task in geometry["tasks"]}
        yield name, geometry, source, [tasks[row] for row in SCENES[name]]


def snap(finder, point):
    return finder.snap_point(np.asarray(point, dtype=np.float32)).tolist()


def horizontal_shift(first, second):
    return math.hypot(first[0] - second[0], first[2] - second[2])


def distance_to_view(rule, point, views):
    nearest = rule.shortest(point, views)
    return float(nearest.geodesic_distance) if nearest is not None else None


def episode_inputs(finder, geometry, source, task, profile):
    row = task["source_row"]
    official = source["episodes"][row]
    if (official["scene_id"] != geometry["source_ref"]
            or official["object_category"] != task["category"]
            or str(official["episode_id"]) != str(task["source_episode_id"])
            or official["start_rotation"] != task["start_rotation"]):
        raise ValueError(f"Official episode differs from frozen row {row}")
    config = geometry["config"]
    rule = SingleFloor(finder, geometry["floors"][task["floor"]]["y"],
                       config["floor_tolerance_m"], config["stop_radius_m"], profile["max_actions"])
    original = official["start_position"]
    start = snap(finder, original)
    if (not rule.in_band(original) or not all(map(math.isfinite, start))
            or horizontal_shift(original, start) > START_XZ_TOLERANCE_M
            or not rule.executed_pose_on_floor(start)):
        raise ValueError(f"Row {row} cannot spawn on this floor at the official horizontal start")
    episode = {**official, "start_position": start}
    goals = source["goals_by_category"][f'{Path(geometry["source_ref"]).name}_{task["category"]}']
    views = rule.viewpoints(goals)
    route = rule.shortest(start, views) if len(views) else None
    if (route is None or not math.isfinite(route.geodesic_distance)
            or route.geodesic_distance <= 0 or not rule.on_floor(route.points)):
        raise ValueError(f"Row {row} has no certified exact same-floor reference")
    length = float(route.geodesic_distance)
    return episode, rule, views, (length, length)


def probe(sim, geometry, source, task, profile, name):
    episode, rule, views, bounds = episode_inputs(sim.pathfinder, geometry, source, task, profile)
    start = episode["start_position"]
    trace = execute(sim, episode, rule, task, actions=["stop"])
    if rule.score(start, views, bounds, trace)["termination"] != "invalid_stop":
        raise ValueError("Negative STOP probe must fail the strict evaluator")
    surface = np.asarray([snap(sim.pathfinder, view) for view in views])
    shifts = np.abs(surface[:, 1] - views[:, 1])
    offsets = np.linalg.norm(surface - views, axis=1)
    positive = None
    for index in np.argsort(offsets, kind="stable"):
        if offsets[index] >= rule.radius:
            break
        point = surface[index].tolist()
        if rule.executed_pose_on_floor(point) and rule.is_stop(point, views):
            trace = execute(sim, {**episode, "start_position": point}, rule, task, actions=["stop"])
            if not rule.score(point, views, bounds, trace)["success"]:
                raise ValueError("Positive STOP did not survive Habitat reset")
            positive = point
            break
    row = task["source_row"]
    original = source["episodes"][row]["start_position"]
    old = read(PREVIOUS / "0.3.0" / f"{name}.{row}.json")["trace"]
    projected = None
    if old["actions"][-1] == "stop":
        terminal = old["positions"][-1]
        adjusted = snap(sim.pathfinder, terminal)
        if horizontal_shift(terminal, adjusted) <= .025 and rule.executed_pose_on_floor(adjusted):
            projected = {"original": terminal, "on_surface": adjusted,
                         "distance_to_view_m": distance_to_view(rule, adjusted, views),
                         "valid_stop": rule.is_stop(adjusted, views)}
    return {"source_row": row, "category": task["category"], "floor": task["floor"],
            "official_start": original, "start": start, "start_offset_y_m": start[1] - original[1],
            "reference_m": bounds[0], "views": len(views),
            "views_under_025_m_from_surface": int((offsets < .025).sum()),
            "median_view_offset_y_m": float(np.median(shifts)),
            "min_view_surface_distance_m": float(offsets.min()),
            "negative_stop_verified": True, "positive_stop_on_surface": positive,
            "old_terminal_projected": projected}


def preflight(batch, profile, previous):
    batch.mkdir()
    rows = list(inputs(previous, SCENES))
    if {row[0] for row in rows} != SCENES.keys():
        raise ValueError("Missing frozen pilot scene")
    geometry_checks = {}
    for name, geometry, source, tasks in rows:
        checks = geometry_checks[name] = {}
        with simulator(geometry, render=False, gpu_device=0, profile=profile) as sim:
            original_settings = mesh_settings(sim.pathfinder.nav_mesh_settings)
            for tag, cell in CELLS.items():
                file = batch / f"{name}.{tag}.navmesh"
                settings = habitat_sim.NavMeshSettings()
                settings.set_defaults()
                settings.cell_height = cell
                settings.agent_height = profile["agent"]["height_m"]
                settings.agent_radius = profile["agent"]["radius_m"]
                finder = sim.pathfinder
                if not sim.recompute_navmesh(finder, settings) or not finder.save_nav_mesh(str(file)):
                    raise RuntimeError(f"Failed to build or save {file}")
                if not finder.load_nav_mesh(str(file)):
                    raise RuntimeError(f"Failed to load {file}")
                actual = mesh_settings(finder.nav_mesh_settings)
                if actual != mesh_settings(settings):
                    raise ValueError(f"Saved NavMesh settings differ: {file}")
                checks[tag] = {"sha256": digest(file), "settings": actual,
                               "area_m2": finder.navigable_area, "original_settings": original_settings,
                               "tasks": [probe(sim, geometry, source, task, profile, name) for task in tasks]}
        first, second = (checks[tag]["settings"] for tag in CELLS)
        if {key for key in first if first[key] != second[key]} != {"cell_height"}:
            raise ValueError(f"More than cell_height changed for {name}")
    for tag in CELLS:
        if not any(t["positive_stop_on_surface"] is not None
                   for checks in geometry_checks.values() for t in checks[tag]["tasks"]):
            raise ValueError(f"No passing STOP control on {tag}")
    write(batch / "manifest.json", {
        **{key: previous[key] for key in ("cohorts", "policy_revision", "model_receipt_sha256", "pointnav_sha256")},
        "previous_manifest_sha256": digest(PREVIOUS / "metadata.json"),
        "execution_commit": revision(), "execution_profile_sha256": digest(VLFM_OFFICIAL_PROFILE),
        "start_xz_tolerance_m": START_XZ_TOLERANCE_M, "cell_height_m": CELLS,
        "habitat_version": habitat_sim.__version__, "scenes": geometry_checks,
    })


def score_result(trace, episode, rule, views, bounds):
    score = rule.score(episode["start_position"], views, bounds, trace)
    return {**score, "actions": len(trace["actions"]), "collisions": trace["collisions"],
            "terminal_distance_m": distance_to_view(rule, trace["positions"][-1], views)}


def evaluate(batch, profile, names, *, replay):
    manifest_path = batch / "manifest.json"
    frozen = read(manifest_path)
    if (frozen["execution_commit"] != revision()
            or frozen["execution_profile_sha256"] != digest(VLFM_OFFICIAL_PROFILE)
            or frozen["habitat_version"] != habitat_sim.__version__):
        raise ValueError("Run the same commit, simulator and profile used in preflight")
    camera = profile["camera"]
    if not replay:
        current = VLFM.metadata(camera)
        if any(current[k] != frozen[k] for k in ("policy_revision", "model_receipt_sha256", "pointnav_sha256")):
            raise ValueError("VLFM artifacts changed since the pilot was frozen")
    manifest_hash = digest(manifest_path)
    results = {}
    for name, geometry, source, tasks in inputs(frozen, names):
        with simulator(geometry, render=not replay, rgbd=True, gpu_device=0, profile=profile) as sim:
            for tag in CELLS:
                file = batch / f"{name}.{tag}.navmesh"
                checks = frozen["scenes"][name][tag]
                if digest(file) != checks["sha256"] or not sim.pathfinder.load_nav_mesh(str(file)):
                    raise ValueError(f"NavMesh changed since preflight: {file}")
                if mesh_settings(sim.pathfinder.nav_mesh_settings) != checks["settings"]:
                    raise ValueError(f"Unexpected physics settings: {file}")
                output = batch / tag
                output.mkdir(exist_ok=True)
                for task, check in zip(tasks, checks["tasks"]):
                    row = task["source_row"]
                    target = output / f"{name}.{row}.json"
                    identity = {"scene": name, "source_row": row, "category": task["category"],
                                "manifest_sha256": manifest_hash, "variant": tag}
                    episode, rule, views, bounds = episode_inputs(sim.pathfinder, geometry, source, task, profile)
                    if (episode["start_position"] != check["start"] or len(views) != check["views"]
                            or abs(bounds[0] - check["reference_m"]) > 1e-6):
                        raise ValueError(f"Geometry differs from preflight: {name}:{row}")
                    if replay:
                        captured = read(target)
                        if any(captured[k] != v for k, v in identity.items()):
                            raise ValueError(f"Unexpected trace identity: {target}")
                        score = score_result(captured["trace"], episode, rule, views, bounds)
                        if score != captured["score"]:
                            raise ValueError(f"Trace and online score disagree: {target}")
                        results.setdefault(tag, []).append({**identity, **score})
                        continue
                    if target.exists():
                        raise FileExistsError(target)
                    policy = VLFM(camera=camera)
                    sim.seed(0)
                    try:
                        trace = execute(sim, episode, rule, task, policy, trace_target=True)
                    finally:
                        policy.close()
                    score = score_result(trace, episode, rule, views, bounds)
                    partial = target.with_suffix(".partial")
                    write(partial, {**identity, "score": score, "trace": trace})
                    partial.rename(target)
                    print(f"{name}:{row} {tag} {score['termination']} {score['actions']} actions", flush=True)
    if replay:
        if any(len(results.get(tag, [])) != sum(map(len, SCENES.values())) for tag in CELLS):
            raise ValueError("Pilot traces missing")
        write(batch / "rescore.json", results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "capture", "rescore"))
    parser.add_argument("--batch", required=True, type=Path)
    parser.add_argument("--scene", choices=SCENES)
    args = parser.parse_args()
    profile = read(VLFM_OFFICIAL_PROFILE)
    if habitat_sim.__version__ != "0.3.0":
        parser.error("Use Habitat-Sim 0.3.0")
    if args.mode == "preflight":
        preflight(args.batch, profile, read(PREVIOUS / "metadata.json"))
    elif args.mode == "capture" and args.scene:
        evaluate(args.batch, profile, (args.scene,), replay=False)
    elif args.mode == "rescore" and not args.scene:
        evaluate(args.batch, profile, SCENES, replay=True)
    else:
        parser.error("Specify exactly one scene for capture only")


if __name__ == "__main__":
    main()
