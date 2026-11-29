#!/usr/bin/env python3
"""Export RGB and floor masks from the fixed-action 20/5 cm pilot."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image

from export_ap_review_topdown import topdown_slice
from objectnav_floor_protocol import ROOT
from run_objectnav_eval import VLFM_OFFICIAL_PROFILE, reset, simulator, write
from run_objectnav_navmesh_pilot import (
    CELLS, digest, episode_inputs, inputs, read, revision, score_result,
)


def capture(batch, output, scene, source_row):
    manifest_path = batch / "manifest.json"
    probe_path = batch / "fixed_action_probe.json"
    frozen = read(manifest_path)
    probe = read(probe_path)
    if probe["manifest_sha256"] != digest(manifest_path) or (
            frozen["execution_profile_sha256"] != digest(VLFM_OFFICIAL_PROFILE)):
        raise ValueError("Pilot manifest or replay profile has changed")
    pair, = (row for row in probe["rows"]
             if row["scene"] == scene and row["source_row"] == source_row)
    (_, geometry, source, tasks), = inputs(frozen, {scene})
    task, = (task for task in tasks if task["source_row"] == source_row)
    profile = read(VLFM_OFFICIAL_PROFILE)
    actions = pair["ch20"]["trace"]["actions"]
    if actions != pair["ch05"]["trace"]["actions"] or actions[-1:] != ["stop"]:
        raise ValueError("The comparison requires matching action lists ending in STOP")
    output.mkdir(parents=True)
    record = {
        "source_commit": frozen["execution_commit"], "capture_commit": revision(),
        "pilot_manifest_sha256": probe["manifest_sha256"], "probe_sha256": digest(probe_path),
        "execution_profile_sha256": digest(VLFM_OFFICIAL_PROFILE),
        "scene": scene, "source_row": source_row, "category": task["category"],
        "camera": profile["camera"], "actions": actions, "variants": {},
    }

    with simulator(geometry, render=True, gpu_device=0, rgbd=True, profile=profile) as sim:
        for tag, cell_height in CELLS.items():
            mesh = batch / f"{scene}.{tag}.navmesh"
            mesh_hash = frozen["scenes"][scene][tag]["sha256"]
            if digest(mesh) != mesh_hash or not sim.pathfinder.load_nav_mesh(str(mesh)):
                raise ValueError(f"Unable to load the frozen mesh {mesh}")
            episode, rule, views, bounds = episode_inputs(sim.pathfinder, geometry, source, task, profile)
            floor_map, _ = topdown_slice(sim.pathfinder, rule.floor, rule.tolerance)
            archived = pair[tag]["trace"]
            reset(sim, episode)
            variant_dir = output / tag
            variant_dir.mkdir()
            positions, collisions, pose_error = [], 0, 0.
            observation = sim.get_sensor_observations()
            for step, action in enumerate([None, *actions]):
                if action and action != "stop":
                    observation = sim.step(action)
                    collisions += int(bool(observation.get("collided", False)))
                position = sim.get_agent(0).get_state().position.tolist()
                positions.append(position)
                pose_error = max(pose_error, float(np.linalg.norm(
                    np.asarray(position) - archived["positions"][step])))
                rgb = Image.fromarray(observation["rgb"][:, :, :3])
                rgb.save(variant_dir / f"{step:04d}.jpg", quality=86)
            captured = {**archived, "positions": positions, "collisions": collisions}
            score = score_result(captured, episode, rule, views, bounds)
            saved_score = pair[tag]["score"]
            if (pose_error > 1e-4 or collisions != archived["collisions"] or
                    score["success"] != saved_score["success"] or
                    abs(score["terminal_distance_m"] - saved_score["terminal_distance_m"]) > 1e-5):
                raise ValueError(f"Rendered replay disagrees with the archived probe for {tag}")
            record["stop_radius_m"] = rule.radius
            record["variants"][tag] = {
                "cell_height_m": cell_height, "mesh_sha256": mesh_hash,
                "floor_map": floor_map, "positions": positions, "score": score,
                "max_replay_position_error_m": pose_error,
            }
            print(f"{tag}: {len(positions)} frames, {pose_error:.8f} m maximum pose error", flush=True)
    write(output / "capture.json", record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--scene", default="ggNAcMh8JPT")
    parser.add_argument("--source-row", type=int, default=19368)
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / "runtime" not in output.parents:
        parser.error("--output must be under project runtime")
    capture(args.batch.resolve(), output, args.scene, args.source_row)
