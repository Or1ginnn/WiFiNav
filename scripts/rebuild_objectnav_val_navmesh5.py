#!/usr/bin/env python3
"""Build the frozen 957-task migration snapshot and audit it without model inference."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time

import habitat_sim

from audit_objectnav_benchmark import audit
from audit_objectnav_val_navmesh5 import ROOT, SOURCE, SOURCE_HASH, digest, frozen_product, load, write
from build_objectnav_ap_smoke import anchor_ap_candidates, shortest
from build_objectnav_benchmark import DECODER, build_scene_products, run
from export_ap_review_topdown import topdown_slice
from objectnav_floor_protocol import load_scene, prepare
from solve_objectnav_rssi_graph import navigation_mesh_path, sample_route


OFFLINE = ROOT / "runtime/diagnostics/objectnav_val_navmesh5_audit_20261129"
AUDIT_HASH = "2cbe7a167c27ef9e8b8297f0ca64f2ccd082157f0120541c602e6c141da791d0"
INDEPENDENT_HASH = "8ea273cc19e88446871cdf6ea703e6f2aa4fe9cfbc4f680ecee0452394ada998"
IDENTITY_PROFILE = ROOT / "configs/benchmark/objectnav_vlfm_apexnav_pilot.json"
SCOPE = "official_val_single_floor_navmesh5_migration"
SCENES = 36
TASKS = 957


def verified_inputs():
    for path, expected in ((SOURCE, SOURCE_HASH), (OFFLINE / "results/summary.json", AUDIT_HASH),
                           (OFFLINE / "independent_geometry.json", INDEPENDENT_HASH)):
        if digest(path) != expected:
            raise ValueError(f"Migration input differs: {path}")
    audit_result = load(OFFLINE / "results/summary.json")
    if audit_result["retained"] != TASKS or audit_result["source_episodes"] != 1000:
        raise ValueError("Migration requires the approved 957-task cohort")
    return load(SOURCE)


def read_audited_scene(scene):
    name = scene["scene"]
    path = OFFLINE / "results/geometry" / f"{name}.json"
    data = load(path)
    rf = load(OFFLINE / "results/radio" / f"{name}.json")
    if data["old_geometry_sha256"] != scene["geometry_sha256"] or rf["geometry_sha256"] != digest(path):
        raise ValueError(f"Geometry and RF audit are inconsistent: {name}")
    mesh = path.with_suffix(".navmesh")
    if digest(mesh) != data["mesh_sha256"] or not math.isclose(data["mesh_settings"]["cell_height"], .05, abs_tol=1e-6):
        raise ValueError(f"Audited mesh was changed: {name}")
    return data, rf, mesh


def candidate_geometry(batch, scene, config, identity):
    name = scene["scene"]
    data, rf, _ = read_audited_scene(scene)
    geometry = frozen_product(scene, "geometry")
    mesh = batch / f"{name}.navmesh"
    if digest(mesh) != data["mesh_sha256"]:
        raise ValueError(f"Frozen mesh changed: {name}")
    finder = habitat_sim.PathFinder()
    if not finder.load_nav_mesh(str(mesh)):
        raise ValueError(f"Cannot open mesh {mesh}")
    audit_by_row = {row["source_row"]: row for row in data["tasks"]}
    tasks = []
    for task in geometry["tasks"]:
        row = audit_by_row[task["source_row"]]
        if row["status"] != "qualified":
            continue
        ref = row["reference"]
        floor_y = data["floors"][task["floor"]]["y"]
        path = shortest(finder, row["start"], ref["path"][-1], floor_y, config["floor_tolerance_m"])
        if path is None or math.dist(path[0], row["start"]) > 1e-4:
            raise ValueError(f"Certified fixed STOP route was not recovered: {name}:{row['source_row']}")
        length = math.fsum(math.dist(a,b) for a,b in zip(path,path[1:]))
        if ref["kind"] != "exact" or abs(length - ref["upper_m"]) > .001:
            raise ValueError(f"Recovered reference differs: {name}:{row['source_row']}")
        tasks.append({
            "source_row": row["source_row"], "source_episode_id": row["source_episode_id"], "category": row["category"],
            "floor": row["floor"], "start_rotation": row["start_rotation"],
            "official_start_position": row["start_original"], "route_xyz": sample_route(path, config["route_step_m"]),
            "reference_m": length, "spl_reference_m": ref["upper_m"],
            "verified_viewpoints_xyz": [path[-1].tolist()],
            "max_height_from_floor_m": max(abs(p[1]-floor_y) for p in path),
        })
    floors = {}
    for key in sorted({task["floor"] for task in tasks}):
        floor = data["floors"][key]
        topdown, mask = topdown_slice(finder, floor["y"], config["floor_tolerance_m"])
        surface = floor["navmesh_check"]
        keep = (surface["near_same_floor_surface"] and surface["original_clearance_rule"]
                and rf["floors"][key]["physical_floor_match"] and finder.is_navigable(floor["ap"]["xyz"]))
        if keep:
            candidates = [{**floor["ap"], "navmesh_clearance_m": round(surface["clearance_m"], 3)}]
        else:
            candidates = anchor_ap_candidates(finder, topdown, mask, floor["y"], config, center_ranked=True)
        candidates = [ap for ap in candidates if abs(ap["xyz"][1] - floor["y"]) <= config["floor_tolerance_m"]]
        if not candidates:
            raise ValueError(f"No AP candidate remains on {name}/{key}")
        floors[key] = {"y": floor["y"], "map": topdown, "candidates": candidates,
                       "ap_policy": "retained" if keep else "reselected"}
    selected = {t["source_row"] for t in tasks}
    audits = []
    for previous in geometry["scope_audit"]:
        row = audit_by_row[previous["source_row"]]
        status = ("selected" if row["source_row"] in selected
                  else "excluded_migration_start" if previous["status"] == "selected" else previous["status"])
        audits.append({**previous, "status": status, "previous_status": previous["status"],
                       "navmesh5_status": row["status"]})
    mesh_name = str(mesh.relative_to(ROOT))
    return {
        **geometry, "navmesh": mesh_name,
        "source_sha256": {**geometry["source_sha256"], mesh_name: data["mesh_sha256"]},
        "config": config, "scope": SCOPE, "execution_commit": identity["execution_commit"],
        "config_sha256": identity["config_sha256"], "tasks": tasks, "requested": len(tasks),
        "scope_audit": audits, "floors": floors,
    }


def build_scene(batch, scene, settings, radio_python, task_workers):
    name = scene["scene"]
    marker = batch / "scenes" / f"{name}.json"
    if marker.exists():
        record = load(marker)
        if any(digest(batch / filename) != value for filename, value in record["files"].items()):
            raise ValueError(f"Changed completed scene {name}")
        return record
    attempt = batch / "attempts" / f"{name}-{time.time_ns()}"
    attempt.mkdir()
    geometry = candidate_geometry(batch, scene, settings["config"], settings["identity"])
    candidates = attempt / f"{name}.ap_candidates.json"
    layout = attempt / f"{name}.geometry.json"
    write(candidates, geometry)
    run(radio_python, "run_objectnav_ap_radio.py", attempt / "ap_selection.log",
        "--geometry", candidates, "--select-layout", "--output", layout)
    geometry = load(layout)
    mesh = Path(geometry["navmesh"]).name
    record = {
        "scene": name, "source_ref": scene["source_ref"], "geometry_sha256": digest(layout),
        "source_episodes": len(geometry["scope_audit"]), "tasks": [],
        "screening": dict(Counter(r["status"] for r in geometry["scope_audit"])),
        "floors": len(geometry["floors"]),
        "ap_selection": dict(Counter(floor["ap_policy"] for floor in geometry["floors"].values())),
        "files": {layout.name: digest(layout), candidates.name: digest(candidates), mesh: digest(batch / mesh)},
    }
    build_scene_products(name, geometry, layout, record, attempt, settings["rules"], radio_python, DECODER,
                         geometry_runner=("verify_objectnav_graph_partitions.py", task_workers))
    for filename, fingerprint in record["files"].items():
        if filename == mesh:
            continue
        destination = batch / filename
        if destination.exists():
            if digest(destination) != fingerprint:
                raise FileExistsError(destination)
        else:
            shutil.copy2(attempt / filename, destination)
    temporary = marker.with_suffix(".partial")
    write(temporary, record)
    temporary.rename(marker)
    return record


def finish(batch, source, settings):
    scenes = [load(batch / "scenes" / f'{s["scene"]}.json') for s in source["scenes"]]
    population = [(s["scene"], t["source_row"]) for s in scenes for t in s["tasks"]]
    if len(scenes) != SCENES or len(set(population)) != TASKS or len(population) != TASKS:
        raise ValueError("Final migration population differs from the approved source")
    verify = []
    for scene in scenes:
        geometry, original, _ = load_scene(batch / "manifest.json", scene, settings["config"], split="val")
        finder = habitat_sim.PathFinder()
        mesh = navigation_mesh_path(geometry)
        if not finder.load_nav_mesh(str(mesh)):
            raise ValueError(f"Cannot audit restored references on {mesh}")
        for task in geometry["tasks"]:
            _, _, views, (lower, upper) = prepare(finder, geometry, original, task, action_budget=500)
            if abs(lower - task["spl_reference_m"]) > .001 or lower != upper:
                raise ValueError(f"Migration SPL cannot be reproduced: {scene['scene']}:{task['source_row']}")
            verify.append({"scene": scene["scene"], "source_row": task["source_row"],
                           "same_floor_views": len(views), "spl_lower_m": lower, "spl_upper_m": upper})
    write(batch / "spl_audit.json", verify)
    rules = settings["rules"]
    review = random.Random(rules["review_seed"]).sample(population, rules["review_count"])
    candidate = batch / "manifest_candidate.json"
    write(candidate, {"format": "wifinav-objectnav-benchmark-v1", "scope": "full", "identity": settings["identity"],
                      "config": settings["config"], "rules": rules, "validation": {"passed": True,
                      "spl_audit_sha256": digest(batch / "spl_audit.json"), "geometry_resolution_m": .05},
                      "source_episodes": 1000, "qualified_episodes": len(population), "scenes": scenes,
                      "review_sample": [{"scene": key, "source_row": row} for key, row in review]})
    checked = audit(candidate)
    write(batch / "audit.json", checked)
    candidate.rename(batch / "manifest.json")
    print(checked, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--finish", action="store_true")
    parser.add_argument("--radio-python", type=Path)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--task-workers", type=int, default=4)
    parser.add_argument("--scene", action="append")
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents or not 1 <= args.workers <= 36 or not 1 <= args.task_workers <= 12:
        parser.error("Expected a project runtime batch and bounded scene and task workers")
    source = verified_inputs()
    config = {**source["config"], "scope": SCOPE, "stop_radius_m": .20}
    rules = {**source["rules"], "scope": SCOPE, "review_seed": "wifinav-objectnav-val-navmesh5-957-v1"}
    identity = {"execution_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "old_manifest_sha256": SOURCE_HASH, "migration_audit_sha256": AUDIT_HASH,
                "execution_profile_sha256": digest(IDENTITY_PROFILE),
                "config_sha256": sha256(json.dumps([config, rules], sort_keys=True).encode()).hexdigest(),
                "navigation_grid_cell_height_m": .05, "population_policy": "retain_previously_selected_if_5cm_qualified"}
    settings = {"identity": identity, "config": config, "rules": rules}
    if args.prepare:
        batch.mkdir()
        (batch / "attempts").mkdir()
        (batch / "scenes").mkdir()
        for scene in source["scenes"]:
            _, _, mesh = read_audited_scene(scene)
            shutil.copy2(mesh, batch / mesh.name)
        write(batch / "inputs.json", settings)
        return
    if load(batch / "inputs.json") != settings:
        raise ValueError("Build parameters or execution commit changed")
    if args.finish:
        finish(batch, source, settings)
        return
    names = set(args.scene or ())
    scenes = [s for s in source["scenes"] if not names or s["scene"] in names]
    if names and len(scenes) != len(names):
        parser.error("One or more scene names are absent from the frozen source")
    if not args.radio_python or not args.radio_python.is_file() or not DECODER.is_file():
        parser.error("Pass the CPU ray interpreter wrapper and ensure the existing Basis decoder is available")
    errors = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        workers = {pool.submit(build_scene, batch, s, settings, args.radio_python,
                               args.task_workers): s["scene"] for s in scenes}
        for future in as_completed(workers):
            name = workers[future]
            try:
                record = future.result()
                print(f"{name}: completed {len(record['tasks'])} tasks", flush=True)
            except (ValueError, RuntimeError, OSError) as exc:
                errors.append(name)
                print(f"{name}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    if errors:
        raise SystemExit(f"Scenes requiring follow-up: {', '.join(sorted(errors))}")


if __name__ == "__main__":
    main()
