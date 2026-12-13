#!/usr/bin/env python3
"""Replay frozen actions and export the actual VLFM obstacle map at steps 25 and 50."""
import argparse
from base64 import b64encode
from contextlib import redirect_stdout
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import subprocess
import sys
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_holdout_20261130/results"
PRIOR = ROOT / "runtime/diagnostics/objectnav_ap_reproduction_20261201"
MANIFEST_SHA = "85a30b1cbba984f226dad7c237ddf3ee99d38c933033046187de3d4f6eec4e83"
PRIOR_SHA = "bd899ee3244f6369199e6859be83ee517525c97958d3a0ff4e06c84959ef3d5c"
STEPS = (25, 50)
MAP_PINS = {
    "vlfm/mapping/base_map.py": "4511ed12bebf6c28ac4e337b8d80435bbb1f9ca51cfdc5c527b62cb9d67c3600",
    "vlfm/mapping/obstacle_map.py": "7f3263105d11f0c693a0cfad66b32e444436760b5cca15b332cb0a852b11c85e",
    "vlfm/policy/base_objectnav_policy.py": "548f9b31f0a84c8a041f298dbefd7af4c227ec751e85a45bbc1d2ea477dea500",
    "vlfm/policy/habitat_policies.py": "880d7b3f949185120689d3f0b44d2b38eeb4c8c90b4b7106320c1fd663a538d7",
    "vlfm/utils/geometry_utils.py": "f00d1fa14c4c3101316cb9417eedb17dd5ffd61268eb94327496d065a5e8366a",
}


def verified_json(path, expected):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"Changed input: {path}")
    return json.loads(raw)


def update_depth_visibility(seen, obstacle_map, depth, camera, position, yaw, cv2):
    """Support 2D visibility only between the camera and real depth returns."""
    width = camera["width"]
    middle = camera["height"] // 2
    columns = np.arange(0, width, 4)
    strip = depth[middle:middle + 12, columns]
    valid = np.isfinite(strip) & (strip > 0.) & (strip < camera["depth_max_m"])
    ray_depth = np.min(np.where(valid, strip, np.inf), axis=0)
    use = np.isfinite(ray_depth)
    forward = ray_depth[use]
    fx = width / (2 * math.tan(math.radians(camera["hfov"]) / 2))
    left = -(columns[use] - width // 2) * forward / fx
    endpoints = position + np.column_stack((forward * math.cos(yaw) - left * math.sin(yaw),
                                             forward * math.sin(yaw) + left * math.cos(yaw)))
    origin, = obstacle_map._xy_to_px(position[None, :])
    pixels = obstacle_map._xy_to_px(endpoints)
    for pixel in pixels:
        cv2.line(seen, tuple(origin), tuple(pixel), color=1, thickness=1)


def snapshot(mapper, seen, start_xz, heading, *, allow_empty=False):
    # VLFM navigation padding and inferred explored pixels do not prove radio visibility.
    occupied = mapper._map & (seen != 0)
    clear = mapper.explored_area & (seen != 0) & ~occupied
    state = np.where(occupied, 2, clear).astype(np.uint8)
    rows, cols = np.nonzero(state)
    if len(rows):
        row, col = int(rows.min()), int(cols.min())
        view = state[row:rows.max()+1, col:cols.max()+1]
    elif allow_empty:
        row, col = (size // 2 for size in state.shape)
        view = state[row:row+1, col:col+1]
    else:
        raise ValueError("No depth-supported map cells to export")
    # Upstream pixel coordinate order is (column, row).
    uv = mapper._px_to_xy(np.array([[col,row], [col+1,row], [col,row+1]]))
    c, s = math.cos(heading), math.sin(heading)
    world = np.array([[start_xz[0]-c*v-s*u, start_xz[1]+s*v-c*u] for u,v in uv])
    return {
        "shape": list(view.shape), "state_b64": b64encode(view.tobytes()).decode(),
        "first_center_xz": world[0].tolist(), "column_step_xz": (world[1]-world[0]).tolist(),
        "row_step_xz": (world[2]-world[0]).tolist(), "step_m": 1. / mapper.pixels_per_meter,
        "known_free": int(np.count_nonzero(view == 1)), "known_obstacle": int(np.count_nonzero(view == 2)),
        "upstream_obstacle_pixels": int(np.count_nonzero(mapper._map)),
        "upstream_explored_pixels": int(np.count_nonzero(mapper.explored_area)),
    }


def map_worker(wire, *, export_frontiers=False, allow_empty_map=False):
    import cv2
    import torch
    import vlfm
    from vlfm.mapping.obstacle_map import ObstacleMap
    from vlfm.policy.base_objectnav_policy import VLFMConfig
    from vlfm.policy.habitat_policies import HabitatMixin

    root = Path(vlfm.__file__).resolve().parents[1]
    for name, digest in MAP_PINS.items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected upstream mapper file: {name}")
    cv2.setNumThreads(1)
    settings = VLFMConfig()
    params = {"min_height": settings.min_obstacle_height, "max_height": settings.max_obstacle_height,
              "agent_radius": settings.agent_radius, "area_thresh": settings.obstacle_map_area_threshold,
              "hole_area_thresh": settings.hole_area_thresh}
    source = sys.stdin.buffer
    while True:
        episode = pickle.load(source)
        if episode is None:
            return
        camera = episode["camera"]
        mapper = ObstacleMap(**params)
        native = episode.get("native_ap", False)
        if native:
            from objectnav_vlfm_baseline import native_sample
            mapper.reset()
        else:
            seen = np.zeros_like(mapper._map, dtype=np.uint8)
        fov = math.radians(camera["hfov"])
        fx = camera["width"] / (2 * math.tan(fov / 2))
        state = SimpleNamespace(_obstacle_map=mapper, _compute_frontiers=True,
                                _camera_height=camera["height_m"], _min_depth=camera["depth_min_m"],
                                _max_depth=camera["depth_max_m"], _camera_fov=fov, _fx=fx, _fy=fx)
        shape = (camera["height"], camera["width"])
        rgb_placeholder = torch.zeros((1, 1, 1, 3), dtype=torch.uint8)
        start_heading = torch.tensor([[0.]], dtype=torch.float32)
        frontier = episode.get("frontier", False)
        map_steps = frozenset(episode.get("map_steps", STEPS))
        if frontier:
            from audit_objectnav_ap_local_map import ObservedMap
            from objectnav_frontier_rssi import predict_frontier_rssi

        history = {}
        for expected in range(episode["last"] + 1):
            step, raw, normalized, x, z, yaw, *receiver = pickle.load(source)
            if step != expected:
                raise ValueError("Unexpected depth-frame order")
            state._observations_cache = {}
            compass = torch.tensor([[yaw]], dtype=torch.float32)
            gps = torch.tensor([[-z,x]], dtype=torch.float32)
            obs = {"rgb": rgb_placeholder, "gps": gps, "compass": compass, "heading": start_heading,
                   "depth": torch.from_numpy(np.frombuffer(normalized, dtype=np.float32).copy().reshape(1,*shape,1))}
            # Invoke the frozen upstream path used by the original VLFM policy.
            HabitatMixin._cache_observations(state, obs)
            if native:
                cache = state._observations_cache
                if (not np.array_equal(mapper._camera_positions[-1], cache["robot_xy"])
                        or mapper._last_camera_yaw != cache["robot_heading"]):
                    raise ValueError("Policy and mapper poses disagree")
                if step in map_steps:
                    result = native_sample(step, cache, mapper, force_map=True)
                else:
                    result = (step, [*map(float, mapper._camera_positions[-1]), mapper._last_camera_yaw], None)
                pickle.dump(result, wire, protocol=4)
                wire.flush()
                continue
            depth = np.frombuffer(raw, dtype=np.float32).reshape(shape)
            update_depth_visibility(seen, mapper, depth, camera,
                                    state._observations_cache["robot_xy"], compass.item(), cv2)
            if frontier:
                position, rssi, queries = receiver
                key = tuple(math.floor(v / .25) for v in position)
                history.setdefault(key, (position, rssi))
                if queries is None:
                    continue
                view = snapshot(mapper, seen, episode["start_xz"], episode["heading"])
                forecasts = predict_frontier_rssi(list(history.values()), queries, ObservedMap(view),
                                                  include_support=episode.get("include_support", False))
                result = {"predictions": forecasts,
                          "observed_cells": len(history)}
            elif step in map_steps:
                result = snapshot(mapper, seen, episode["start_xz"], episode["heading"],
                                  allow_empty=allow_empty_map)
                if export_frontiers:
                    has_depth = result["known_free"] or result["known_obstacle"]
                    result["frontier_xy"] = mapper.frontiers.tolist() if has_depth else []
            else:
                continue
            pickle.dump((step,result), wire, protocol=4)
            wire.flush()


def capture(output, gpu):
    import habitat_sim
    import quaternion

    from objectnav_vlfm_baseline import normalize_depth
    from run_objectnav_eval import VLFM_APEXNAV_PROFILE, reset, simulator
    from run_objectnav_vlfm_rssi_holdout import case_inputs, development_inputs

    if habitat_sim.__version__ != "0.3.0":
        raise ValueError("Expected Habitat-Sim 0.3.0")
    manifest = verified_json(PRIOR / "manifest.json", MANIFEST_SHA)
    prior = verified_json(PRIOR / "results.json", PRIOR_SHA)
    source = {name: verified_json(SOURCE / name, pin) for name, pin in manifest["source_pins"].items()}
    original = {row["case"]: row for row in source["results.json"] if row["track"] == "no_signal"}
    profile = verified_json(VLFM_APEXNAV_PROFILE, source["manifest.json"]["profile_sha256"])
    camera = profile["camera"]
    _, _, scenes = development_inputs()

    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"], "CUDA_VISIBLE_DEVICES": "",
           "PYTHONDONTWRITEBYTECODE": "1"}
    command = [os.environ["WIFINAV_VLFM_PYTHON"], __file__, "worker"]
    reports = []
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as worker:
        for item in manifest["cases"]:
            key = item["case"]
            trace = original[key]["trace"]
            _, geometry, _, _, episode = case_inputs(SOURCE, key, item["source"], scenes)
            saved = next(row for row in prior["tasks"] if row["case"] == key)
            checkpoints = [n for n in STEPS if n in range(saved["last_scored_action"] + 1)]
            last = max(checkpoints)
            report = {"case": key, "checkpoints": {}, "captured_frames": last + 1,
                      "max_replay_position_error_m": 0.}
            with simulator(geometry, render=True, gpu_device=gpu, rgbd=True, profile=profile) as sim:
                reset(sim, episode)
                initial = sim.get_agent(0).get_state()
                heading = float(quaternion.as_rotation_vector(initial.rotation)[1])
                initial_xz = initial.position[[0,2]].tolist()
                report["start_xyz"] = initial.position.tolist()
                pickle.dump({"last": last, "camera": camera, "start_xz": initial_xz, "heading": heading},
                            worker.stdin, protocol=4)
                observations = sim.get_sensor_observations()
                for step in range(last + 1):
                    if step > 0 and trace["actions"][step-1] != "stop":
                        observations = sim.step(trace["actions"][step-1])
                    state = sim.get_agent(0).get_state()
                    error = math.dist(state.position, trace["positions"][step])
                    if error > 1e-4:
                        raise ValueError(f"Pose drift at {key}/{step}: {error}")
                    report["max_replay_position_error_m"] = max(report["max_replay_position_error_m"],error)
                    theta = float(quaternion.as_rotation_vector(state.rotation * initial.rotation.inverse())[1])
                    dx, _, dz = state.position - initial.position
                    x, z = math.cos(heading)*dx - math.sin(heading)*dz, math.sin(heading)*dx + math.cos(heading)*dz
                    depth = np.asarray(observations["depth"], dtype=np.float32)
                    norm = normalize_depth(depth, camera["depth_min_m"], camera["depth_max_m"])
                    pickle.dump((step,depth.tobytes(),norm.tobytes(),x,z,theta),worker.stdin,protocol=4)
                    worker.stdin.flush()
                    if step in checkpoints:
                        label, data = pickle.load(worker.stdout)
                        if label != step:
                            raise ValueError(f"Map arrived out of order for {key}")
                        report["checkpoints"][str(step)] = data
            reports.append(report)
            print(key, "maps", list(report["checkpoints"]), "pose error", report["max_replay_position_error_m"], flush=True)
        pickle.dump(None, worker.stdin, protocol=4)
        worker.stdin.flush()
        if worker.wait() != 0:
            raise RuntimeError("Frozen VLFM map worker failed")
    result = {"execution_commit": subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip(),
              "camera": camera, "upstream_files": MAP_PINS, "source_manifest_sha256": MANIFEST_SHA,
              "source_results_sha256": PRIOR_SHA, "tasks": reports}
    with output.open("x") as f:
        json.dump(result,f,ensure_ascii=False,allow_nan=False,separators=(",",":"))
        f.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    jobs = parser.add_subparsers(dest="mode", required=True)
    worker = jobs.add_parser("worker")
    worker.add_argument("--export-frontiers", action="store_true")
    worker.add_argument("--allow-empty-map", action="store_true")
    replay = jobs.add_parser("capture")
    replay.add_argument("output", type=Path)
    replay.add_argument("--gpu", type=int, default=0)
    args = parser.parse_args()
    if args.mode == "worker":
        wire = sys.stdout.buffer
        with redirect_stdout(sys.stderr):
            map_worker(wire, export_frontiers=args.export_frontiers, allow_empty_map=args.allow_empty_map)
    else:
        capture(args.output,args.gpu)
