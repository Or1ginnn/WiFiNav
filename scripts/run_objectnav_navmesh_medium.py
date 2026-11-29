#!/usr/bin/env python3
"""Freeze and evaluate the 48-row fine-NavMesh VLFM development batch."""

import argparse
from hashlib import sha256
import math
from pathlib import Path

import habitat_sim

from objectnav_floor_protocol import ACTIONS, PROTOCOL, ROOT, SingleFloor, load_scene
from objectnav_vlfm_baseline import VLFM
from run_objectnav_apex_pilot import PROFILE, VERSION, score
from run_objectnav_eval import execute, simulator, write
from run_objectnav_navmesh_pilot import (
    PREVIOUS, SCENES, START_XZ_TOLERANCE_M, digest, episode_inputs,
    horizontal_shift, mesh_settings, probe, read, revision, snap,
)
from run_objectnav_sim_compare import capture, scene_inputs


SEED = "wifinav-navmesh5-medium-v1"
SCENE_COUNT = 6
CASE_COUNT = 48
SOURCE = {
    "label": "new80",
    "manifest": "runtime/diagnostics/objectnav_vlfm_20261129_version100/train80/manifest.json",
    "sha256": "f574aa3a5b6c6cbcf8491acb87246e7d9ae811888534f397fc221057f7200ab7",
}


def scene_order(row):
    return sha256(f'{SEED}:{row[2]["scene"]}'.encode()).digest()


def build_mesh(sim, path, profile):
    settings = habitat_sim.NavMeshSettings()
    settings.set_defaults()
    settings.cell_height = .05
    settings.cell_size = .05
    settings.agent_height = profile["agent"]["height_m"]
    settings.agent_radius = profile["agent"]["radius_m"]
    settings.agent_max_climb = .20
    finder = sim.pathfinder
    if (not sim.recompute_navmesh(finder, settings) or not finder.save_nav_mesh(str(path))
            or not finder.load_nav_mesh(str(path)) or mesh_settings(finder.nav_mesh_settings) != mesh_settings(settings)):
        raise ValueError(f"Cannot build and load the pinned NavMesh: {path}")


def preflight(batch, profile, protocol, scenes):
    model = VLFM.metadata(profile["camera"])
    old = read(PREVIOUS / "metadata.json")
    if any(model[k] != old[k] for k in ("policy_revision", "model_receipt_sha256", "pointnav_sha256")):
        raise ValueError("VLFM model artifacts changed")
    batch.mkdir()
    meshes = {}
    for path, config, scene, _ in scenes:
        name = scene["scene"]
        geometry, source, _ = load_scene(path, scene, config, split="train")
        mesh = batch / f"{name}.navmesh"
        with simulator(geometry, render=False, gpu_device=0, profile=profile) as sim:
            installed_area = sim.pathfinder.navigable_area
            build_mesh(sim, mesh, profile)
            cases = {}
            for task in geometry["tasks"]:
                row = task["source_row"]
                check = probe(sim, geometry, source, task, profile, name)
                episode, strict, views, bounds = episode_inputs(sim.pathfinder, geometry, source, task, profile)
                main = SingleFloor(strict.finder, strict.floor, strict.tolerance, profile["stop_radius_m"],
                                   strict.action_budget)
                point = check["positive_stop_on_surface"]
                if point is None:
                    raise ValueError(f"No valid surface STOP probe: {name}:{row}")
                start = episode["start_position"]
                early = execute(sim, episode, main, task, actions=["stop"])
                arrival = execute(sim, {**episode, "start_position": point}, main, task, actions=["stop"])
                if (main.score(start, views, bounds, early)["termination"] != "invalid_stop"
                        or not main.score(point, views, bounds, arrival)["success"]):
                    raise ValueError(f"Unexpected CPU STOP probe score: {name}:{row}")
                cases[str(row)] = check
            ap_checks = {}
            for floor, info in geometry["floors"].items():
                ap, = (a for a in info["candidates"] if a["id"] == "AP-01")
                surface = snap(sim.pathfinder, ap["xyz"])
                ap_checks[floor] = {
                    "ap_id": "AP-01", "position": ap["xyz"],
                    "horizontal_offset_m": horizontal_shift(ap["xyz"], surface),
                    "on_original_floor": abs(surface[1] - info["y"]) <= config["floor_tolerance_m"],
                } if all(map(math.isfinite, surface)) else {"ap_id": "AP-01", "on_original_floor": False}
            meshes[name] = {"sha256": digest(mesh), "settings": mesh_settings(sim.pathfinder.nav_mesh_settings),
                            "area_m2": sim.pathfinder.navigable_area, "installed_area_m2": installed_area,
                            "tasks": cases, "ap_checks": ap_checks}
        print(f"{name}: {len(cases)} certified tasks", flush=True)
    if sum(len(entry["tasks"]) for entry in meshes.values()) != CASE_COUNT:
        raise ValueError("Preflight must verify the full frozen set")
    write(batch / "metadata.json", {**protocol, **model, "meshes": meshes})


def frozen_references(finder, batch, frozen, name, geometry, source, profile):
    mesh = batch / f"{name}.navmesh"
    checks = frozen["meshes"][name]
    if digest(mesh) != checks["sha256"] or not finder.load_nav_mesh(str(mesh)):
        raise ValueError(f"Could not load the frozen NavMesh: {mesh}")
    if mesh_settings(finder.nav_mesh_settings) != checks["settings"]:
        raise ValueError(f"Loaded physics settings differ from preflight: {name}")
    for task in geometry["tasks"]:
        row = task["source_row"]
        check = checks["tasks"][str(row)]
        episode, strict, views, bounds = episode_inputs(finder, geometry, source, task, profile)
        if (episode["start_position"] != check["start"] or len(views) != check["views"]
                or not math.isclose(bounds[0], check["reference_m"], abs_tol=1e-6)):
            raise ValueError(f"Reference changed after preflight: {name}:{row}")
        yield row, task["category"], episode, strict, views, bounds


def score_references(batch, profile, frozen, scenes):
    for path, config, scene, cohort in scenes:
        name = scene["scene"]
        geometry, source, _ = load_scene(path, scene, config, split="train")
        finder = habitat_sim.PathFinder()
        for row, category, episode, strict, views, bounds in frozen_references(
                finder, batch, frozen, name, geometry, source, profile):
            result = {"scene": name, "source_row": row, "category": category, "cohort": cohort,
                      "mesh_sha256": frozen["meshes"][name]["sha256"]}
            yield result, episode, strict, views, bounds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--scene", action="append")
    mode.add_argument("--score", action="store_true")
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents or habitat_sim.__version__ != VERSION:
        parser.error("Use Habitat-Sim 0.3.0 and a batch inside project runtime")

    profile = read(PROFILE)
    protocol = {"run_id": batch.name, "split": "train", "track": "no_signal", "selection_seed": SEED,
                "execution_commit": revision(), "execution_profile": profile, "execution_profile_sha256": digest(PROFILE),
                "habitat_sim_version": VERSION, "actions": ACTIONS, "floor_protocol": PROTOCOL,
                "cell_height_m": .05, "start_max_horizontal_shift_m": START_XZ_TOLERANCE_M, "cohorts": [SOURCE]}
    candidates = (row for row in scene_inputs(protocol) if row[2]["scene"] not in SCENES)
    scenes = sorted(candidates, key=scene_order)[:SCENE_COUNT]
    names = {scene["scene"] for _, _, scene, _ in scenes}
    if len(names) != SCENE_COUNT or sum(scene["tasks"] for _, _, scene, _ in scenes) != CASE_COUNT:
        raise ValueError("Expected 48 tasks across six frozen development scenes")
    if args.preflight:
        preflight(batch, profile, protocol, scenes)
        return
    frozen = read(batch / "metadata.json")
    if any(frozen[k] != v for k, v in protocol.items()) or frozen["meshes"].keys() != names:
        raise ValueError("Pilot inputs changed since preflight")
    if args.score:
        score(batch, profile, frozen, scenes, references=score_references(batch, profile, frozen, scenes))
    elif set(args.scene) <= names and len(set(args.scene)) == len(args.scene):
        def episodes(finder, name, geometry, source):
            return {row: episode for row, _, episode, _, _, _ in frozen_references(
                finder, batch, frozen, name, geometry, source, profile)}
        capture(scenes, profile, frozen, batch, set(args.scene), 0, rebuilt_episodes=episodes)
    else:
        parser.error("Use distinct scene names from the frozen sample")


if __name__ == "__main__":
    main()
