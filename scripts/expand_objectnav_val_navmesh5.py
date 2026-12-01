#!/usr/bin/env python3
"""Extend the frozen 957-task snapshot and independently audit all 1,000 rows."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import shutil
import subprocess

import habitat_sim
import numpy as np

from audit_objectnav_benchmark import audit
from audit_objectnav_val_navmesh5 import ROOT, digest, load, reference, write
from build_objectnav_ap_smoke import anchor_ap_candidates, floor_anchors, shortest
from build_objectnav_benchmark import DECODER, build_scene_products, run
from export_ap_review_topdown import topdown_slice
from objectnav_floor_protocol import SingleFloor, load_scene, prepare
from rebuild_objectnav_val_navmesh5 import read_audited_scene, verified_inputs
from run_objectnav_eval import execute, simulator
from solve_objectnav_rssi_graph import sample_route

PREVIOUS = ROOT / "runtime/diagnostics/objectnav_val_navmesh5_957_20261129/manifest.json"
PREVIOUS_HASH = "51f7b977f1a5ef0ac52beffd89d015a0d2a08a19b969309c0f68e720821fee4b"
SCOPE = "official_val_single_floor_navmesh5_full1000"
SNAP_M = .05
PROFILE = ROOT / "configs/benchmark/objectnav_vlfm_apexnav_pilot.json"


def joined(old, new):
    if old.keys() & new.keys():
        raise ValueError("Duplicate task in an incremental product")
    return {**old, **new}


def build_task(source, geometry, finder, row, floor_y, profile):
    episode = source["episodes"][row["source_row"]]
    cfg = geometry["config"]
    rule = SingleFloor(finder, floor_y, cfg["floor_tolerance_m"], cfg["stop_radius_m"], profile["max_actions"])
    original = episode["start_position"]
    start = finder.snap_point(np.asarray(original, dtype=np.float32)).tolist()
    if (not rule.in_band(original) or not rule.executed_pose_on_floor(start)
            or math.hypot(start[0] - original[0], start[2] - original[2]) > SNAP_M):
        raise ValueError(f"Start fails uniform 5 cm projection: {row['source_row']}")
    goals = source["goals_by_category"][f"{Path(geometry['source_ref']).name}_{episode['object_category']}"]
    ref = reference(finder, rule, start, rule.viewpoints(goals), None)
    if not ref or ref["kind"] != "exact":
        raise ValueError(f"Cannot certify exact reference: {row['source_row']}")
    path = shortest(finder, start, ref["path"][-1], floor_y, cfg["floor_tolerance_m"])
    if path is None:
        raise ValueError(f"No fixed reference STOP path: {row['source_row']}")
    length = math.fsum(math.dist(a, b) for a, b in zip(path, path[1:]))
    if abs(length - ref["upper_m"]) > .001:
        raise ValueError(f"Rebuilt geometric distance differs: {row['source_row']}")
    return {
        "source_row": row["source_row"], "source_episode_id": episode["episode_id"],
        "category": episode["object_category"], "floor": row["floor"],
        "start_rotation": episode["start_rotation"], "official_start_position": original,
        "route_xyz": sample_route(path, cfg["route_step_m"]), "reference_m": length,
        "spl_reference_m": ref["upper_m"], "verified_viewpoints_xyz": [path[-1].tolist()],
        "max_height_from_floor_m": max(abs(p[1] - floor_y) for p in path),
    }


def combine_graph(old, delta, geometry_sha, identity):
    shared = old["floors"].keys() & delta["floors"].keys()
    if any(old["floors"][key] != delta["floors"][key] for key in shared):
        raise ValueError("Added task graph uses a different shared floor graph")
    result = {key: value for key, value in old.items()
              if not key.endswith("_sha256") and key != "execution_commit"}
    return {**result, "floors": {**old["floors"], **delta["floors"]},
            "tasks": joined(old["tasks"], delta["tasks"]), "geometry_sha256": geometry_sha,
            "execution_commit": identity["execution_commit"]}


def check_radio(previous, current):
    for fid, floor in previous["floors"].items():
        old, = floor["candidates"].values()
        new, = current["floors"][fid]["candidates"].values()
        for key in ("grid_int8", "covered_bits", "coverage_above_weak"):
            if new[key] != old[key]:
                raise ValueError(f"Frozen RSSI grid changed for {fid}")
        if any(new["tasks"][key] != value for key, value in old["tasks"].items()):
            raise ValueError(f"Frozen route RSSI profile changed for {fid}")


def add_tasks(geometry, source, rows, stage, mesh, scan, settings, radio_python, task_workers):
    finder = habitat_sim.PathFinder()
    if not finder.load_nav_mesh(str(mesh)):
        raise ValueError(f"Cannot read NavMesh {mesh}")
    cfg = geometry["config"]
    anchors = floor_anchors(source["episodes"], cfg["floor_tolerance_m"])
    floors = {}
    tasks = []
    for row in rows:
        fid = row["floor"]
        y = anchors[int(fid[1:]) - 1]
        if fid in geometry["floors"]:
            floors[fid] = geometry["floors"][fid]
            y = floors[fid]["y"]
        elif fid not in floors:
            topdown, mask = topdown_slice(finder, y, cfg["floor_tolerance_m"])
            floors[fid] = {"y": y, "map": topdown, "ap_policy": "new_floor",
                           "candidates": anchor_ap_candidates(finder, topdown, mask, y, cfg, center_ranked=True)}
        tasks.append(build_task(source, geometry, finder, row, y, settings["profile"]))
    pool = stage / f"{scan}.ap_candidates.json"
    layout = stage / f"{scan}.geometry.json"
    write(pool, {**geometry, "tasks": tasks, "requested": len(tasks), "floors": floors})
    run(radio_python, "run_objectnav_ap_radio.py", stage / "select.log",
        "--geometry", pool, "--select-layout", "--output", layout)
    new_geometry = load(layout)
    for fid, spec in new_geometry["floors"].items():
        if fid in geometry["floors"] and spec != geometry["floors"][fid]:
            raise ValueError(f"Frozen AP moved at {scan}/{fid}")
        if fid not in geometry["floors"]:
            geometry["ap_floor_validation"][fid] = new_geometry["ap_floor_validation"][fid]
            geometry["floors"][fid] = spec
    geometry["tasks"] = sorted(geometry["tasks"] + tasks, key=lambda task: task["source_row"])
    record = {"tasks": [], "files": {}, "source_episodes": len(rows), "floors": len(floors)}
    return build_scene_products(scan, new_geometry, layout, record, stage, settings["rules"], radio_python, DECODER,
                                geometry_runner=("verify_objectnav_graph_partitions.py", task_workers))


def build_scene(batch, prior, scene, census_scene, settings, radio_python, task_workers):
    scan = scene["scene"]
    marker = batch / "scenes" / f"{scan}.json"
    if marker.exists():
        record = load(marker)
        if any(digest(batch / name) != sha for name, sha in record["files"].items()):
            raise ValueError(f"Completed artifact changed for {scan}")
        return record

    def old(label):
        path = PREVIOUS.with_name(f"{scan}.{label}.json")
        if digest(path) != scene["files"][path.name]:
            raise ValueError(f"Prior artifact changed: {path}")
        return load(path)

    geometry, source, _ = load_scene(PREVIOUS, scene, prior["config"])
    data, _, mesh = read_audited_scene(census_scene)
    if digest(mesh) != geometry["source_sha256"][geometry["navmesh"]]:
        raise ValueError(f"Prior and audited NavMesh mismatch for {scan}")
    original_mesh = geometry["navmesh"]
    mesh_out = batch / mesh.name
    shutil.copy2(mesh, mesh_out)
    new_mesh_name = str(mesh_out.relative_to(ROOT))
    geometry["source_sha256"] = {k: v for k, v in geometry["source_sha256"].items() if k != original_mesh}
    geometry["source_sha256"][new_mesh_name] = data["mesh_sha256"]
    identity, cfg = settings["identity"], settings["config"]
    geometry.update(navmesh=new_mesh_name, scope=SCOPE, config=cfg,
                    execution_commit=identity["execution_commit"], config_sha256=identity["config_sha256"])
    original_rows = {t["source_row"] for t in geometry["tasks"]}
    extra = [row for row in data["tasks"] if row["source_row"] not in original_rows]
    stage = batch / "attempts" / scan
    stage.mkdir()
    delta = add_tasks(geometry, source, extra, stage, mesh_out, scan, settings, radio_python,
                      task_workers) if extra else {"tasks": []}
    geometry["requested"] = len(geometry["tasks"])
    geometry["scope_audit"] = [{**item, "status": "selected"} for item in geometry["scope_audit"]]
    layout = batch / f"{scan}.geometry.json"
    write(layout, geometry)
    geometry_sha = digest(layout)
    graph_out = batch / f"{scan}.navmesh_graph.json"
    new_graph = stage / graph_out.name
    graph = combine_graph(old("navmesh_graph"),
                          load(new_graph) if extra else {"floors": {}, "tasks": {}}, geometry_sha, identity)
    graph["component_graph_sha256"] = [scene["files"][graph_out.name], *([digest(new_graph)] if extra else [])]
    write(graph_out, graph)
    graph_hash = digest(graph_out)
    files = [layout, mesh_out, graph_out]
    for label in ("rssi_reference", "cross_reference"):
        product = batch / f"{scan}.{label}.json"
        ref = old(label)
        sources = [scene["files"][product.name]]
        if extra:
            added_path = stage / product.name
            ref["tasks"] = joined(ref["tasks"], load(added_path)["tasks"])
            sources.append(digest(added_path))
        write(product, {**ref, "geometry_sha256": geometry_sha, "graph_sha256": graph_hash,
                        "execution_commit": identity["execution_commit"], "component_reference_sha256": sources})
        files.append(product)
    old_radio = old("radio")
    radio = batch / f"{scan}.radio.json"
    if extra:
        run(radio_python, "run_objectnav_ap_radio.py", stage / "full_radio.log",
            "--geometry", layout, "--basis-decoder", DECODER, "--output", radio)
        check_radio(old_radio["radio"], load(radio)["radio"])
    else:
        write(radio, {**old_radio, "geometry": geometry, "geometry_sha256": geometry_sha,
                      "source_radio_commit": old_radio["radio_commit"], "radio_commit": identity["execution_commit"]})
    files.append(radio)
    record = {**scene, "geometry_sha256": geometry_sha, "floors": len(geometry["floors"]),
              "tasks": sorted(scene["tasks"] + delta["tasks"], key=lambda row: row["source_row"]),
              "screening": {"selected": geometry["requested"]},
              "ap_selection": dict(Counter(floor["ap_policy"] for floor in geometry["floors"].values())),
              "files": {p.name: digest(p) for p in files}, "added_rows": [r["source_row"] for r in extra]}
    cache = marker.with_suffix(".partial")
    write(cache, record)
    cache.rename(marker)
    print(f"{scan}: {len(record['tasks'])} accepted, {len(extra)} added", flush=True)
    return record


def check_scores(batch, scenes, settings, prior):
    before = {row["scene"]: row for row in prior["scenes"]}
    evidence = []
    for scene in scenes:
        name = scene["scene"]
        old, _, _ = load_scene(PREVIOUS, before[name], prior["config"])
        geometry, source, _ = load_scene(batch / "manifest_candidate.json", scene, settings["config"])
        by_row = {task["source_row"]: task for task in geometry["tasks"]}
        if any(by_row[task["source_row"]] != task for task in old["tasks"]):
            raise ValueError(f"Preserved task geometry changed in {name}")
        if any(geometry["floors"][floor] != spec for floor, spec in old["floors"].items()):
            raise ValueError(f"Preserved AP layout changed in {name}")
        for label in ("rssi_reference", "cross_reference"):
            old_ref = load(PREVIOUS.with_name(f"{name}.{label}.json"))["tasks"]
            new_ref = load(batch / f"{name}.{label}.json")["tasks"]
            if any(new_ref[key] != value for key, value in old_ref.items()):
                raise ValueError(f"Preserved route changed in {name}/{label}")
        finder = habitat_sim.PathFinder()
        if not finder.load_nav_mesh(str(ROOT / geometry["navmesh"])):
            raise ValueError(f"Cannot verify final mesh for {name}")
        probes = []
        for task in geometry["tasks"]:
            episode, rule, views, bounds = prepare(finder, geometry, source, task, action_budget=500)
            if bounds[0] != bounds[1] or abs(bounds[0] - task["spl_reference_m"]) > .001:
                raise ValueError(f"SPL differs for {name}:{task['source_row']}")
            start, official = episode["start_position"], task["official_start_position"]
            shift = math.hypot(start[0] - official[0], start[2] - official[2])
            row = {"scene": name, "source_row": task["source_row"], "start_xz_shift_m": shift,
                   "spl_reference_m": bounds[0], "legal_views": len(views),
                   "start_is_legal_stop": rule.is_stop(start, views)}
            evidence.append(row)
            if task["source_row"] in scene["added_rows"]:
                probes.append((task, episode, rule, views, bounds, row))
        if probes:
            with simulator(geometry, render=False, gpu_device=0, profile=settings["profile"]) as sim:
                for task, episode, rule, views, bounds, row in probes:
                    early = execute(sim, episode, rule, task, actions=["stop"])
                    start = episode["start_position"]
                    arrival = {**episode, "start_position": task["route_xyz"][-1]}
                    arrived = execute(sim, arrival, rule, task, actions=["stop"])
                    if (bool(rule.score(start, views, bounds, early)["success"]) != row["start_is_legal_stop"]
                            or not rule.score(arrival["start_position"], views, bounds, arrived)["success"]):
                        raise ValueError(f"STOP probes differ in {name}:{task['source_row']}")
                    row["habitat_stop_probes_passed"] = True
    return evidence


def finish(batch, prior, settings):
    scenes = [load(batch / "scenes" / f"{r['scene']}.json") for r in prior["scenes"]]
    population = [(scene["scene"], row["source_row"]) for scene in scenes for row in scene["tasks"]]
    expected = {(s["scene"], i) for s in prior["scenes"] for i in range(s["source_episodes"])}
    if len(population) != 1000 or set(population) != expected or sum(len(s["added_rows"]) for s in scenes) != 43:
        raise ValueError("Population differs from the 1,000 official tasks")
    rules = settings["rules"]
    sample = random.Random(rules["review_seed"]).sample(population, rules["review_count"])
    candidate = batch / "manifest_candidate.json"
    manifest = {"format": prior["format"], "scope": "full", "identity": settings["identity"],
                "config": settings["config"], "rules": rules, "validation": {"passed": True, "geometry_resolution_m": .05},
                "source_episodes": 1000, "qualified_episodes": 1000, "scenes": scenes,
                "review_sample": [{"scene": scene, "source_row": row} for scene, row in sample]}
    write(candidate, manifest)
    scores = check_scores(batch, scenes, settings, prior)
    score_path = batch / "spl_audit.json"
    write(score_path, scores)
    manifest["validation"]["spl_audit_sha256"] = digest(score_path)
    frozen_candidate = batch / "manifest_verified.json"
    write(frozen_candidate, manifest)
    checked = audit(frozen_candidate)
    write(batch / "audit.json", checked)
    frozen_candidate.rename(batch / "manifest.json")
    print(checked, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("stage", choices=("prepare", "build", "finish"))
    parser.add_argument("--radio-python", type=Path)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--task-workers", type=int, default=4)
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents or not 1 <= args.workers <= 16 or not 1 <= args.task_workers <= 12:
        parser.error("Use a project runtime batch with bounded workers")
    if digest(PREVIOUS) != PREVIOUS_HASH:
        raise ValueError("Prior manifest is not the approved snapshot")
    prior = load(PREVIOUS)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if args.stage == "prepare":
        batch.mkdir()
        (batch / "attempts").mkdir()
        (batch / "scenes").mkdir()
        config = {**prior["config"], "scope": SCOPE, "start_snap_max_xz_m": SNAP_M}
        rules = {**prior["rules"], "scope": SCOPE, "review_seed": "wifinav-objectnav-val-navmesh5-full1000-v1"}
        identity = {**prior["identity"], "execution_commit": commit, "prior_manifest_sha256": PREVIOUS_HASH,
                    "population_policy": "all_official_rows_certified_on_same_floor",
                    "config_sha256": sha256(json.dumps([config, rules], sort_keys=True).encode()).hexdigest()}
        write(batch / "inputs.json", {"identity": identity, "config": config, "rules": rules, "profile": load(PROFILE)})
        return
    settings = load(batch / "inputs.json")
    if settings["identity"]["execution_commit"] != commit:
        raise ValueError("Execution commit changed after freeze")
    if args.stage == "finish":
        finish(batch, prior, settings)
        return
    source = {scene["scene"]: scene for scene in verified_inputs()["scenes"]}
    if not args.radio_python or not args.radio_python.is_file():
        parser.error("Specify the existing CPU radio wrapper")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(build_scene, batch, prior, scene, source[scene["scene"]], settings,
                               args.radio_python, args.task_workers) for scene in prior["scenes"]]
        for future in futures:
            future.result()


if __name__ == "__main__":
    main()
