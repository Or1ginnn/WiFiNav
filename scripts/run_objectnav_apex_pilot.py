#!/usr/bin/env python3
"""Validate frozen VLFM on WiFiNav development tasks with ApexNav V2 settings."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import habitat_sim

from objectnav_floor_protocol import ACTIONS, ROOT, PROTOCOL, SingleFloor, load_scene
from objectnav_vlfm_baseline import VLFM
from run_objectnav_dev import TRAIN_MANIFEST_SHA256, diagnostics, summarize
from run_objectnav_eval import simulator, write
from run_objectnav_navmesh_pilot import mesh_settings
from run_objectnav_sim_compare import capture, reference_inputs, scene_inputs


PROFILE = ROOT / "configs/benchmark/objectnav_vlfm_apexnav_pilot.json"
TRAIN_MANIFEST = "runtime/diagnostics/objectnav_train_ap_review_20261124/manifest.json"
REFERENCE_BATCH = ROOT / "runtime/diagnostics/objectnav_vlfm_20261129_version100"
VERSION = "0.3.0"


def read(path):
    return json.loads(path.read_bytes())


def hash_file(path):
    return sha256(path.read_bytes()).hexdigest()


def freeze(batch, profile, frozen, scenes):
    meshes = {}
    for path, config, scene, _ in scenes:
        geometry, _, _ = load_scene(path, scene, config, split="train")
        navmesh = ROOT / "data/scene_datasets" / Path(geometry["source_ref"]).with_suffix(".navmesh")
        with simulator(geometry, render=False, gpu_device=0, profile=profile) as sim:
            finder = sim.pathfinder
            if not finder.is_loaded or finder.nav_mesh_settings is None:
                raise ValueError(f"Cannot identify the installed navigation mesh for {navmesh}")
            meshes[scene["scene"]] = {"path": str(navmesh.relative_to(ROOT)), "sha256": hash_file(navmesh),
                                      "settings": mesh_settings(finder.nav_mesh_settings),
                                      "navigable_area_m2": finder.navigable_area}
    cases = [result for result, _, _, _, _ in reference_inputs(scenes, profile)]
    if len(cases) != 20 or len({(r["scene"], r["source_row"]) for r in cases}) != 20:
        raise ValueError("Expected the 20 distinct frozen development rows")
    model = VLFM.metadata(profile["camera"])
    previous = read(REFERENCE_BATCH / "metadata.json")
    if any(previous[k] != model[k] for k in ("policy_revision", "model_receipt_sha256", "pointnav_sha256")):
        raise ValueError("Model receipt differs from the previous VLFM validation")
    batch.mkdir()
    write(batch / "cases.json", cases)
    write(batch / "metadata.json", {**frozen, **model, "meshes": meshes,
                                   "cases_sha256": hash_file(batch / "cases.json")})


def score(batch, profile, frozen, scenes, *, references=None):
    records = []
    expected = set()
    inputs = reference_inputs(scenes, profile) if references is None else references
    for task, episode, strict, views, bounds in inputs:
        filename = f"{task['scene']}.{task['source_row']}.json"
        expected.add(filename)
        item = read(batch / VERSION / filename)
        keys = {**task, **{k: frozen[k] for k in ("execution_commit", "run_id")}, "version": VERSION}
        if any(item.get(k) != v for k, v in keys.items()):
            raise ValueError(f"Unexpected trace identity: {filename}")
        trace = item["trace"]
        if trace["observed_rssi_samples"] or trace["observed_rssi_missing"] or trace["labeled_frames"]:
            raise ValueError(f"Unexpected online observation: {filename}")
        if len(trace["target_observations"]) != len(trace["actions"]):
            raise ValueError(f"Detector trace does not cover the actions: {filename}")
        main = SingleFloor(strict.finder, strict.floor, strict.tolerance, profile["stop_radius_m"],
                           strict.action_budget)
        outcome = main.score(episode["start_position"], views, bounds, trace)
        alternate = strict.score(episode["start_position"], views, bounds, trace)
        if outcome["termination"] == "incomplete" or alternate["success"] > outcome["success"]:
            raise ValueError(f"Invalid paired scores: {filename}")
        records.append({**task, "navigation": outcome, "navigation_10cm": alternate, "trace": trace,
                        "diagnostics": diagnostics(main, views, trace, outcome)})
    expected_count = sum(scene["tasks"] for _, _, scene, _ in scenes)
    if len(records) != expected_count or {p.name for p in (batch / VERSION).glob("*.json")} != expected:
        raise ValueError(f"Expected the complete {expected_count}-task capture")
    alternate_records = [{**r, "navigation": r["navigation_10cm"],
                          "diagnostics": {**r["diagnostics"], "category_stage":
                                          ("success" if r["navigation_10cm"]["success"] else
                                           "seen_unsuccessful" if r["diagnostics"]["detectable_target_frames"]
                                           else "target_not_seen")}} for r in records]
    results = {"20cm": summarize(records), "10cm": summarize(alternate_records),
               "cases_by_scene": dict(Counter(r["scene"] for r in records)),
               "rescued_by_wider_threshold": [{"scene": r["scene"], "source_row": r["source_row"]}
                                               for r in records if r["navigation"]["success"]
                                               and not r["navigation_10cm"]["success"]]}
    write(batch / "results.json", records)
    write(batch / "summary.json", results)
    print(json.dumps(results, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--scene", action="append")
    mode.add_argument("--score", action="store_true")
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents or habitat_sim.__version__ != VERSION:
        parser.error("Use Habitat-Sim 0.3.0 and a batch inside project runtime")
    profile = read(PROFILE)
    protocol = {"run_id": batch.name, "split": "train", "track": "no_signal",
                "execution_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "execution_profile": profile, "execution_profile_sha256": hash_file(PROFILE),
                "habitat_sim_version": VERSION, "actions": ACTIONS, "floor_protocol": PROTOCOL,
                "cohorts": [{"label": "original20", "manifest": TRAIN_MANIFEST, "sha256": TRAIN_MANIFEST_SHA256}]}
    scenes = list(scene_inputs(protocol))
    names = {scene["scene"] for _, _, scene, _ in scenes}
    if len(scenes) != 5 or sum(scene["tasks"] for _, _, scene, _ in scenes) != 20:
        raise ValueError("Expected the frozen 5-scene development manifest")
    if args.preflight:
        freeze(batch, profile, protocol, scenes)
        return
    frozen = read(batch / "metadata.json")
    if (any(frozen[k] != v for k, v in protocol.items())
            or frozen["cases_sha256"] != hash_file(batch / "cases.json")):
        raise ValueError("Pilot protocol or cases changed since preflight")
    for mesh in frozen["meshes"].values():
        if hash_file(ROOT / mesh["path"]) != mesh["sha256"]:
            raise ValueError(f"NavMesh changed after preflight: {mesh['path']}")
    if args.score:
        score(batch, profile, frozen, scenes)
    elif set(args.scene) <= names and len(set(args.scene)) == len(args.scene):
        capture(scenes, profile, frozen, batch, set(args.scene), 0)
    else:
        parser.error("Use distinct scene names from the frozen manifest")


if __name__ == "__main__":
    main()
