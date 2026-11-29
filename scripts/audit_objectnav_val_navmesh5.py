#!/usr/bin/env python3
"""Audit formal HM3D ObjectNav tasks and frozen wireless references on a 5 cm NavMesh."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import statistics
import subprocess

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "runtime/diagnostics/objectnav_val_full_20261128_v3_checkpoint/manifest.json"
SOURCE_HASH = "96a7946a41d5183873125d9defc13a2b7124355827ab59fb2f52e2b6f69c5383"
PROFILE = ROOT / "configs/benchmark/objectnav_vlfm_apexnav_pilot.json"
PATH_XZ_TOLERANCE_M = .025
STEPS = {"fine": .01875, "cross": .0375}


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)


def frozen_product(scene, label):
    filename = f'{scene["scene"]}.{label}.json'
    path = SOURCE.with_name(filename)
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != scene["files"][filename]:
        raise ValueError(f"Changed formal artifact: {filename}")
    return json.loads(raw)


def physical_route(finder, rule, path, start, views):
    from audit_objectnav_benchmark import physical_check
    from run_objectnav_navmesh_pilot import horizontal_shift, snap

    if path is None:
        return {"status": "no_legacy_route"}
    points = [snap(finder, p) for p in path]
    if any(not all(map(math.isfinite, p)) for p in points):
        return {"status": "no_finite_surface"}
    offset = max(horizontal_shift(p, s) for p, s in zip(path, points))
    y_offset = max(abs(p[1] - s[1]) for p, s in zip(path, points))
    result = {"max_horizontal_shift_m": offset, "max_vertical_shift_m": y_offset}
    if offset > PATH_XZ_TOLERANCE_M:
        return {**result, "status": "horizontal_surface_gap"}
    if math.dist(points[0], start) > 1e-4:
        return {**result, "status": "different_start"}
    if not rule.on_floor(points):
        return {**result, "status": "outside_floor"}
    if not rule.is_stop(points[-1], views):
        return {**result, "status": "no_legal_stop"}
    try:
        physical_check(finder, points, rule.floor, rule.tolerance)
    except ValueError:
        return {**result, "status": "segment_not_traversable"}
    return {**result, "status": "valid", "path": points}


def reference(finder, rule, start, views, old_task):
    """Return a certified route with an exact distance or an honest interval."""
    if not len(views):
        return None
    route = rule.shortest(start, views)
    if route is None or not math.isfinite(route.geodesic_distance) or route.geodesic_distance <= 0:
        return None
    lower = float(route.geodesic_distance)

    def proof(query):
        points = [p.tolist() for p in query.points]
        if (math.dist(points[0], start) <= 1e-4 and rule.on_floor(points)
                and rule.is_stop(points[-1], views)):
            return points
        return None

    points = proof(route)
    if points is not None:
        return {"lower_m": lower, "upper_m": lower, "path": points, "kind": "exact"}
    upper = math.inf
    if old_task is not None:
        retained = physical_route(finder, rule, old_task["route_xyz"], start, views)
        if retained["status"] == "valid":
            points = retained["path"]
            upper = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    # The unconstrained native result is a lower bound. Each same-floor
    # witness provides an upper bound even if a competing native path exits.
    direct = np.linalg.norm(views - start, axis=1)
    for idx in np.argsort(direct, kind="stable"):
        if direct[idx] >= upper:
            break
        candidate = rule.shortest(start, [views[idx]])
        if candidate is None or candidate.geodesic_distance <= 0 or candidate.geodesic_distance >= upper:
            continue
        witness = proof(candidate)
        if witness is not None:
            points, upper = witness, float(candidate.geodesic_distance)
    if points is None or upper + 1e-4 < lower:
        return None
    upper = max(lower, upper)
    return {"lower_m": lower, "upper_m": upper, "path": points,
            "kind": "exact" if upper - lower < 1e-6 else "bounded"}


def geometry_audit(batch, scene):
    from build_objectnav_ap_smoke import floor_anchors
    from export_ap_review_topdown import topdown_slice
    from objectnav_floor_protocol import SingleFloor, load_scene
    from run_objectnav_eval import simulator
    from run_objectnav_navmesh_medium import build_mesh
    from run_objectnav_navmesh_pilot import START_XZ_TOLERANCE_M, horizontal_shift, mesh_settings, snap

    scan = scene["scene"]
    old = load(SOURCE)
    geometry, source, _ = load_scene(SOURCE, scene, old["config"], split="val")
    config = geometry["config"]
    profile = load(PROFILE)
    tolerance = config["floor_tolerance_m"]
    frozen = {r["source_row"]: r for r in geometry["scope_audit"]}
    chosen = {r["source_row"]: r for r in geometry["tasks"]}
    if (set(frozen) != set(range(scene["source_episodes"]))
            or {n for n, r in frozen.items() if r["status"] == "selected"} != chosen.keys()
            or {r["source_row"] for r in scene["tasks"]} != chosen.keys()):
        raise ValueError(f"Formal task identities disagree: {scan}")
    old_routes = {name: frozen_product(scene, label) for name, label in
                  (("fine", "rssi_reference"), ("cross", "cross_reference"))} if chosen else {}
    for name, artifact in old_routes.items():
        if (not artifact["independent_solver_checked"] or artifact["sampling_steps_m"] != [STEPS[name]]
                or set(artifact["tasks"]) != {str(row) for row in chosen}):
            raise ValueError(f"Unexpected frozen route metadata: {scan}/{name}")
    anchors = floor_anchors(source["episodes"], tolerance)
    output = batch / "geometry"
    mesh = output / f"{scan}.navmesh"
    rows, floors = [], {}
    with simulator(geometry, render=False, gpu_device=0, profile=profile) as sim:
        installed = mesh_settings(sim.pathfinder.nav_mesh_settings)
        build_mesh(sim, mesh, profile)
        finder = sim.pathfinder
        for key, floor in geometry["floors"].items():
            ap, = floor["candidates"]
            point = ap["xyz"]
            surface = snap(finder, point)
            try:
                newmap, _ = topdown_slice(finder, floor["y"], tolerance)
            except ValueError as error:
                if not str(error).startswith("Habitat returned an empty slice"):
                    raise
                newmap = None
            if all(map(math.isfinite, surface)):
                xz = horizontal_shift(point, surface)
                clearance = float(finder.distance_to_closest_obstacle(surface, 1.))
                matched = xz <= PATH_XZ_TOLERANCE_M and abs(surface[1] - floor["y"]) <= tolerance + 1e-5
                ap_check = {"surface": surface, "horizontal_shift_m": xz, "clearance_m": clearance,
                            "near_same_floor_surface": matched,
                            "original_clearance_rule": config["ap_min_clearance_m"] <= clearance
                            <= config["ap_max_clearance_m"]}
            else:
                ap_check = {"near_same_floor_surface": False, "original_clearance_rule": False}
            floors[key] = {"y": floor["y"], "ap": ap, "navmesh_check": ap_check, "map": newmap}
        for row, episode in enumerate(source["episodes"]):
            previous = frozen[row]
            task = chosen.get(row)
            initial = episode["start_position"]
            layer = min(range(len(anchors)), key=lambda i: abs(anchors[i] - initial[1]))
            floor = anchors[layer]
            floor_id = f"L{layer + 1}"
            if task is not None and task["floor"] != floor_id:
                raise ValueError(f"The frozen floor assignment changed: {scan}:{row}")
            rule = SingleFloor(finder, floor, tolerance, profile["stop_radius_m"], profile["max_actions"])
            start = snap(finder, initial)
            finite = all(map(math.isfinite, start))
            shift = horizontal_shift(initial, start) if finite else None
            item = {"source_row": row, "source_episode_id": episode["episode_id"], "category": episode["object_category"],
                    "old_status": previous["status"], "floor": floor_id, "start_original": initial,
                    "start_rotation": episode["start_rotation"], "start": start if finite else None, "start_xz_shift_m": shift}
            if not finite or not rule.in_band(initial) or not rule.in_band(start) or not rule.executed_pose_on_floor(start):
                item["status"] = "start_outside_floor"
            elif shift > START_XZ_TOLERANCE_M:
                item["status"] = "start_horizontal_shift"
            else:
                asset_name = Path(geometry["source_ref"]).name
                goals = source["goals_by_category"][f'{asset_name}_{episode["object_category"]}']
                views = rule.viewpoints(goals)
                ref = reference(finder, rule, start, views, task)
                item.update(status="qualified" if ref else "no_verified_same_floor_viewpoint",
                            legal_view_count=len(views), reference=ref)
                if task is not None and ref is not None:
                    ap = floors[floor_id]["ap"]["id"]
                    item["routes"] = {}
                    for name, artifact in old_routes.items():
                        legacy = artifact["tasks"][str(row)][ap]
                        old_baseline = legacy.get("baseline_route_xyz", task["route_xyz"])
                        if any(math.dist(legacy["route_xyz"][i], old_baseline[i]) > .005 for i in (0, -1)):
                            raise ValueError(f"Legacy pair endpoints disagree: {scan}:{row}/{name}")
                        item["routes"][name] = {
                            "baseline": physical_route(finder, rule, old_baseline, start, views),
                            "oracle": physical_route(finder, rule, legacy["route_xyz"], start, views),
                            "old_baseline_weak_m": legacy["baseline_profile"]["weak_length_m"],
                            "old_baseline_outage_m": legacy["baseline_profile"]["outage_length_m"],
                            "old_oracle_weak_m": legacy["profile"]["weak_length_m"],
                            "old_oracle_outage_m": legacy["profile"]["outage_length_m"],
                        }
                    item["old_fixed_stop_reference_m"] = task["reference_m"]
            rows.append(item)
        settings, area = mesh_settings(finder.nav_mesh_settings), finder.navigable_area
    result = {"scene": scan, "source_ref": geometry["source_ref"], "old_geometry_sha256": scene["geometry_sha256"],
              "mesh_sha256": digest(mesh), "mesh_settings": settings, "old_mesh_settings": installed,
              "mesh_area_m2": area, "config": config, "floors": floors, "tasks": rows}
    write(output / f"{scan}.json", result)
    print(f'{scan}: {dict(Counter(r["status"] for r in rows))}', flush=True)


def radio_audit(batch, scene):
    import drjit as dr
    from run_objectnav_ap_radio import (
        FLOOR_ALIGNMENT_TOLERANCE_M, floor_grid, floor_matches, habitat_to_glb,
        physical_mesh, semantic_geometry, signal_for_anchor, summarize_profile,
    )
    from solve_objectnav_rssi_graph import sample_route

    dr.set_thread_count(2)
    scan = scene["scene"]
    source = batch / "geometry" / f"{scan}.json"
    geo = load(source)
    asset = ROOT / "data/scene_datasets" / geo["source_ref"]
    stem = asset.name.removesuffix(".basis.glb")
    structural, tags, _ = semantic_geometry(asset.with_name(stem + ".semantic.glb"), asset.with_name(stem + ".semantic.txt"))
    physical = physical_mesh(asset)[0]
    config = geo["config"]
    floors = {}

    def evaluate(points, ap):
        receivers = habitat_to_glb(points, config["rx_height_above_floor_m"])
        values, _ = signal_for_anchor(structural, tags, ap["xyz"], receivers, config)
        if not np.isfinite(values).all():
            raise ValueError(f"Nonfinite RSSI in {scan}")
        return values

    for key, floor in geo["floors"].items():
        ap = floor["ap"]
        if floor["map"] is None:
            values = np.empty(0)
        else:
            _, _, points = floor_grid(floor, config["rssi_grid_step_m"])
            values = evaluate(points, ap)
        floors[key] = {
            "physical_floor_match": bool(floor_matches(physical, [ap["xyz"]], FLOOR_ALIGNMENT_TOLERANCE_M)[0]),
            "walkable_samples": len(values),
            "coverage_above_weak": float(np.mean(values >= config["weak_threshold_dbm"])) if len(values) else None,
        }

    def route_metrics(path, step, ap):
        points = np.asarray(sample_route(path, step))
        values = evaluate(points, ap)
        lengths = np.linalg.norm(np.diff(points, axis=0), axis=1).tolist()
        return summarize_profile(values.tolist(), {"segment_lengths_m": lengths}, config)

    rows = {}
    for row in geo["tasks"]:
        if row["status"] != "qualified" or row["floor"] not in geo["floors"]:
            continue
        ap = geo["floors"][row["floor"]]["ap"]
        record = {}
        for kind, step in STEPS.items():
            retained = row.get("routes", {}).get(kind)
            record[kind] = {"new_reference": route_metrics(row["reference"]["path"], step, ap)}
            if retained is not None:
                for role in ("baseline", "oracle"):
                    if retained[role]["status"] == "valid":
                        record[kind][role] = route_metrics(retained[role]["path"], step, ap)
        rows[str(row["source_row"])] = record
    write(batch / "radio" / f"{scan}.json", {"geometry_sha256": digest(source), "floors": floors, "tasks": rows})
    print(f"{scan}: {len(rows)} RSSI audits", flush=True)


def aggregate(batch, manifest):
    old_status, new_status, references, paths, ap, shift = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    rejected, restored, scene_rows = [], [], []
    main_deltas = []
    for scene in manifest["scenes"]:
        scan = scene["scene"]
        geometry_path = batch / "geometry" / f"{scan}.json"
        geo = load(geometry_path)
        radio = load(batch / "radio" / f"{scan}.json")
        if radio["geometry_sha256"] != digest(geometry_path):
            raise ValueError(f"RSSI used a different geometry version: {scan}")
        if len(geo["tasks"]) != scene["source_episodes"]:
            raise ValueError(f"Missing audit rows: {scan}")
        local = Counter()
        for key, floor in geo["floors"].items():
            point = floor["navmesh_check"]
            rf = radio["floors"][key]
            ap.update({"total": 1, "on_surface": point["near_same_floor_surface"],
                       "clearance": point["near_same_floor_surface"] and point["original_clearance_rule"],
                       "physical": rf["physical_floor_match"], "rssi": rf["coverage_above_weak"] is not None})
            if (point["near_same_floor_surface"] and point["original_clearance_rule"] and rf["physical_floor_match"]
                    and rf["coverage_above_weak"] is not None):
                ap["all_checks"] += 1
        for row in geo["tasks"]:
            old = row["old_status"] == "selected"
            new = row["status"] == "qualified"
            ident = {"scene": scan, "source_row": row["source_row"], "floor": row["floor"],
                     "category": row["category"], "status": row["status"], "old_status": row["old_status"]}
            new_status[row["status"]] += 1
            old_status[row["old_status"]] += 1
            local["retained"] += int(old and new)
            if old and not new:
                rejected.append(ident)
            if new and not old:
                restored.append(ident)
            if not (old and new):
                continue
            references[row["reference"]["kind"]] += 1
            main_deltas.append(row["reference"]["lower_m"] - row["old_fixed_stop_reference_m"])
            result = radio["tasks"][str(row["source_row"])]
            for step in STEPS:
                pair = row["routes"][step]
                rf = result[step]
                for role in ("baseline", "oracle"):
                    paths[f'{step}_{role}_{pair[role]["status"]}'] += 1
                    if role in rf:
                        shift[f"{step}_{role}_rssi"] += rf[role]["available"]
                shift[f"{step}_new_reference_rssi"] += rf["new_reference"]["available"]
                if "baseline" in rf and "oracle" in rf:
                    paths[f"{step}_both_valid"] += 1
                    cost = lambda m: tuple(round(m[k], 6) for k in ("outage_length_m", "weak_length_m", "length_m"))
                    paths[f"{step}_oracle_worse"] += cost(rf["oracle"]) > cost(rf["baseline"])
                    paths[f"{step}_oracle_better"] += cost(rf["oracle"]) < cost(rf["baseline"])
        scene_rows.append({"scene": scan, **local})
    if sum(new_status.values()) != 1000 or old_status["selected"] != 961 or len(scene_rows) != 36:
        raise ValueError("Unexpected census denominators")
    report = {"source_episodes": 1000, "old_selected": 961, "old_status": dict(old_status),
              "new_status": dict(new_status), "same_population": not (rejected or restored),
              "retained": sum(references.values()), "formerly_selected_not_qualified": rejected,
              "formerly_excluded_now_qualified": restored, "spl_references": dict(references), "ap": dict(ap),
              "route_checks": dict(paths), "signal_checks": dict(shift), "scenes": scene_rows,
              "old_fixed_stop_to_new_reference_median_delta_m": statistics.median(main_deltas),
              "audit_scope": "revalidate legacy paths and rescore RF; no new RSSI-optimal graph",
              "legacy_bundle_transfer_passed": not (rejected or restored) and ap["all_checks"] == ap["total"]
              and all(paths[f"{step}_both_valid"] == 961 and paths[f"{step}_oracle_worse"] == 0 for step in STEPS)}
    write(batch / "summary.json", report)
    print({k: v for k, v in report.items() if not isinstance(v, list)}, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("geometry", "radio", "aggregate"))
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents or not 1 <= args.workers <= 24:
        parser.error("Expected a project runtime batch and 1–24 CPU workers")
    if digest(SOURCE) != SOURCE_HASH:
        raise ValueError("The existing formal benchmark changed")
    manifest = load(SOURCE)
    identity = {"source_sha256": SOURCE_HASH, "profile_sha256": digest(PROFILE),
                "execution_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "gpu_and_model_calls": 0}
    if args.mode == "geometry":
        batch.mkdir()
        (batch / "geometry").mkdir()
        write(batch / "inputs.json", identity)
    elif load(batch / "inputs.json") != identity:
        raise ValueError("Use the original audit commit and inputs")
    if args.mode == "aggregate":
        aggregate(batch, manifest)
        return
    if args.mode == "radio":
        (batch / "radio").mkdir()
    operation = geometry_audit if args.mode == "geometry" else radio_audit
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        parser.error("Run this audit with CUDA_VISIBLE_DEVICES empty")
    from multiprocessing import get_context
    with ProcessPoolExecutor(max_workers=args.workers, mp_context=get_context("spawn")) as pool:
        futures = [pool.submit(operation, batch, scene) for scene in manifest["scenes"]]
        for job in futures:
            job.result()


if __name__ == "__main__":
    main()
