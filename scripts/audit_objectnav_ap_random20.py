#!/usr/bin/env python3
"""Evaluate the frozen AP localizer on a random draw of new HM3D train trajectories."""
import argparse
import json
from pathlib import Path
import random

from audit_objectnav_ap_receiver import (
    CHECKPOINTS, PROFILE, TURN_DEGREES, evaluate_packets, make_scene, metrics,
    sampled_receiver_poses, simulate,
)
from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_wireless_reception import MAX_INTERACTIONS, serialize_observations

SOURCE = ROOT / "runtime/diagnostics/objectnav_vlfm_20261129_navmesh5_medium48/results"
METADATA_SHA = "c3be9ecd92435ba5f1b63edfe2cba1171afcbe5ff40d853a959b4a2b5f75a9e1"
TRACE_SHA = "d5ed67c090297000e48f0e25762ab6676a8fb600cbd90d3add9302caf4dab191"
PREVIOUS = ROOT / "runtime/diagnostics/objectnav_wireless_reception_20261201/attempt01/manifest.json"
PREVIOUS_SHA = "69aa7142e5d2849209d525d4f3db58be1c1d67b228446e0de817bf0ee92facfe"
SAMPLE_SEED = 20261201
SAMPLE_COUNT = 20


def source_traces():
    episodes = verified_json(SOURCE / "results.json", TRACE_SHA)
    traces = {f"{row['scene']}.{row['source_row']}": row for row in episodes}
    if len(episodes) != 48 or len(traces) != len(episodes):
        raise ValueError("Expected 48 unique scored train trajectories")
    return traces


def freeze(directory):
    import habitat_sim
    from export_ap_review_topdown import topdown_slice
    from objectnav_floor_protocol import load_scene
    from run_objectnav_sim_compare import scene_inputs

    source = verified_json(SOURCE / "metadata.json", METADATA_SHA)
    previous = verified_json(PREVIOUS, PREVIOUS_SHA)
    traces = source_traces()
    settings = previous["settings"]
    profile = source["execution_profile_sha256"]
    verified_json(PROFILE, profile)
    if (source["split"] != "train" or source["track"] != "no_signal" or source["cell_height_m"] != .05
            or source["habitat_sim_version"] != habitat_sim.__version__
            or {trace["scene"] for trace in traces.values()} & {row["scene"] for row in previous["cases"]}
            or settings["max_interactions"] != MAX_INTERACTIONS
            or not settings["deterministic_ray_solver"]
            or previous["source"] != {"profile_sha256": profile, "policy_revision": source["policy_revision"],
                                      "model_receipt_sha256": source["model_receipt_sha256"]}):
        raise ValueError("The frozen navigation or channel protocol does not match")
    selected = random.Random(SAMPLE_SEED).sample(sorted(traces), SAMPLE_COUNT)
    directory.mkdir()
    cases, maps = {}, {}
    chosen_scenes = {traces[key]["scene"] for key in selected}
    for path, config, scene, _ in scene_inputs(source):
        name = scene["scene"]
        if name not in chosen_scenes:
            continue
        geometry, _, _ = load_scene(path, scene, config, split="train")
        mesh = SOURCE / f"{name}.navmesh"
        mesh_sha = source["meshes"][name]["sha256"]
        finder = habitat_sim.PathFinder()
        if digest(mesh) != mesh_sha or not finder.load_nav_mesh(str(mesh)):
            raise ValueError(f"Invalid 5 cm NavMesh for {name}")
        tasks = {task["source_row"]: task for task in geometry["tasks"]}
        for key in selected:
            record = traces[key]
            if record["scene"] != name:
                continue
            task = tasks[record["source_row"]]
            last = record["navigation"]["scored_actions"]
            trace = record["trace"]
            if (task["category"] != record["category"] or record["mesh_sha256"] != mesh_sha
                    or len(trace["positions"]) != len(trace["actions"]) + 1
                    or not 0 <= last <= len(trace["actions"])
                    or trace["positions"][0] != source["meshes"][name]["tasks"][str(task["source_row"])]["start"]):
                raise ValueError(f"Scored trajectory mismatch for {key}")
            floor = geometry["floors"][task["floor"]]
            ap, = (item for item in floor["candidates"] if item["id"] == "AP-01")
            floor_key = f"{name}/{task['floor']}"
            if floor_key not in maps:
                maps[floor_key], _ = topdown_slice(finder, floor["y"], config["floor_tolerance_m"])
            target = directory / f"{key}.geometry.json"
            write(target, {**geometry, "tasks": [task],
                           "floors": {task["floor"]: {**floor, "candidates": [ap]}}})
            cases[key] = {"case": key, "scene": name, "floor": task["floor"], "category": task["category"],
                          "geometry_sha256": digest(target), "mesh_sha256": mesh_sha,
                          "scored_actions": last, "navigation_success": record["navigation"]["success"],
                          "termination": record["navigation"]["termination"]}
    write(directory / "maps.json", maps)
    write(directory / "manifest.json", {
        "execution_commit": commit(), "split": "train", "track": "no_signal", "sample_seed": SAMPLE_SEED,
        "eligible_cases": sorted(traces), "cases": [cases[key] for key in selected],
        "scene_count": len(chosen_scenes), "floor_count": len(maps), "maps_sha256": digest(directory / "maps.json"),
        "source": {"path": str(SOURCE.relative_to(ROOT)), "metadata_sha256": METADATA_SHA,
                   "results_sha256": TRACE_SHA, **previous["source"], "previous_manifest_sha256": PREVIOUS_SHA},
        "settings": {**settings, "full_trace": True, "checkpoints": CHECKPOINTS, "score_radius_m": 2.},
    })


def manifest_inputs(directory):
    path = directory / "manifest.json"
    manifest = json.loads(path.read_bytes())
    if manifest["execution_commit"] != commit() or manifest["split"] != "train":
        raise ValueError("Unexpected experiment identity")
    return manifest, digest(path)


def replay(directory, scene):
    import drjit as dr
    import mitsuba as mi

    dr.set_thread_count(2)
    manifest, sha = manifest_inputs(directory)
    rows = [row for row in manifest["cases"] if row["scene"] == scene]
    geometries = [verified_json(directory / f"{row['case']}.geometry.json", row["geometry_sha256"]) for row in rows]
    traces = source_traces()
    scratch = directory / scene
    scratch.mkdir()
    world, structure = make_scene(geometries[0], scratch)
    results, observations = [], []
    for row, geometry in zip(rows, geometries, strict=True):
        trace = traces[row["case"]]["trace"]
        last = row["scored_actions"]
        indexes, xyz, offsets, heading = sampled_receiver_poses(trace, geometry, TURN_DEGREES, last)
        truth, packets, evidence = simulate(world, structure, geometry, row, xyz, offsets,
                                            max_interactions=MAX_INTERACTIONS, deterministic=True)
        result = evaluate_packets(row, trace, last, last, indexes, xyz, offsets, truth, packets, evidence)
        result["termination"] = row["termination"]
        result["navigation_success"] = row["navigation_success"]
        results.append(result)
        observations.append({"case": row["case"], **serialize_observations(indexes, xyz, heading, packets)})
        final = result["checkpoints"][str(last)]
        print(row["case"], last, final["packets"], final["sample_count"], final["errors_m"], flush=True)
    receipt = {"execution_commit": commit(), "manifest_sha256": sha, "backend": mi.variant()}
    write(scratch / "observations.json", {**receipt, "tasks": observations})
    write(scratch / "results.json", {**receipt, "tasks": results})


def summarize(directory):
    manifest, sha = manifest_inputs(directory)
    parts = {scene: json.loads((directory / scene / "results.json").read_bytes())
             for scene in sorted({row["scene"] for row in manifest["cases"]})}
    if any(part["execution_commit"] != commit() or part["manifest_sha256"] != sha for part in parts.values()):
        raise ValueError("Mixed experiment versions")
    combined = [task for part in parts.values() for task in part["tasks"]]
    by_case = {task["case"]: task for task in combined}
    if len(combined) != SAMPLE_COUNT or set(by_case) != {row["case"] for row in manifest["cases"]}:
        raise ValueError("Incomplete or duplicate results")
    tasks = [by_case[row["case"]] for row in manifest["cases"]]
    final = [task["checkpoints"][str(task["final_step"])] for task in tasks]
    write(directory / "results.json", {
        "manifest_sha256": sha, "execution_commit": commit(), "settings": manifest["settings"],
        "backends": {key: value["backend"] for key, value in parts.items()},
        "source": manifest["source"], "tasks": tasks,
        "summary": {str(step): metrics([task["checkpoints"][str(step)] for task in tasks
                                        if str(step) in task["checkpoints"]]) for step in CHECKPOINTS}
        | {"final": metrics(final)},
        "at_final": {"all_blocked": metrics([r for r in final if r["blocked_points"] == r["sample_count"]]),
                     "some_clear": metrics([r for r in final if r["blocked_points"] < r["sample_count"]])},
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    operations = parser.add_subparsers(dest="command", required=True)
    operations.add_parser("freeze")
    operations.add_parser("scene").add_argument("scene")
    operations.add_parser("summarize")
    args = parser.parse_args()
    if args.command == "freeze":
        freeze(args.directory)
    elif args.command == "scene":
        replay(args.directory, args.scene)
    else:
        summarize(args.directory)


if __name__ == "__main__":
    main()
