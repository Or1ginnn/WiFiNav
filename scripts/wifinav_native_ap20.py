"""Rebuild VLFM native maps and pose tracks over the fixed December 1 AP development replay."""
import argparse
import math
import os
from pathlib import Path
import pickle
import subprocess

import numpy as np

from audit_objectnav_vlfm_maps import ROOT, MAP_PINS, verified_json
from audit_objectnav_frontier_prediction import commit, write
from objectnav_vlfm_baseline import normalize_depth, VLFM_REVISION


def checkpoints(last):
    return sorted({last, *(i for i in (25, 50) if i <= last)})


def observation(state, initial, depth, heading, camera):
    # Same simulated GPS and compass interface as run_objectnav_eval.execute.
    import quaternion
    yaw = float(quaternion.as_rotation_vector(state.rotation * initial.rotation.inverse())[1])
    dx, _, dz = state.position - initial.position
    x = math.cos(heading)*dx - math.sin(heading)*dz
    z = math.sin(heading)*dx + math.cos(heading)*dz
    norm = normalize_depth(depth, camera["depth_min_m"], camera["depth_max_m"])
    return norm.tobytes(), x, z, yaw


def check_pose(pose, x, z, yaw):
    error = math.dist(pose[:2], [-z, -x])
    if (not np.isfinite(pose).all() or error > 1e-5
            or abs(math.remainder(pose[2]-yaw, 2*math.pi)) > 1e-5):
        raise ValueError("VLFM map frame differs from episode forward/left")
    return error


def capture(args):
    import habitat_sim
    import quaternion
    from audit_objectnav_ap_random20 import SOURCE, source_traces
    from audit_objectnav_receiver_v2 import COHORTS
    from run_objectnav_eval import simulator, reset, VLFM_APEXNAV_PROFILE

    manifest = verified_json(*COHORTS["development"])
    if (habitat_sim.__version__ != "0.3.0" or manifest["source"]["policy_revision"] != VLFM_REVISION
            or len(manifest["cases"]) != 20 or not 0 <= args.index < args.parts):
        raise ValueError("Invalid cohort or runtime")
    profile = verified_json(VLFM_APEXNAV_PROFILE, manifest["source"]["profile_sha256"])
    camera = profile["camera"]
    traces = source_traces()
    output = args.output / ("part%d" % args.index)
    output.mkdir(exist_ok=False)
    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"], "CUDA_VISIBLE_DEVICES": "",
           "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("LD_PRELOAD", None)
    cmd = [env["WIFINAV_VLFM_PYTHON"], str(ROOT / "scripts/audit_objectnav_vlfm_maps.py"), "worker"]
    write(output/"metadata.json", dict(commit=commit(), manifest_sha256=COHORTS["development"][1],
          parts=args.parts, index=args.index, upstream=MAP_PINS, source=manifest["source"],
          device=os.environ.get("CUDA_VISIBLE_DEVICES"), simulator=habitat_sim.__version__))
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as worker:
        for spec in manifest["cases"][args.index::args.parts]:
            key = spec["case"]
            last = spec["scored_actions"]
            trace = traces[key]["trace"]
            geom = verified_json(COHORTS["development"][0].parent/(key+".geometry.json"), spec["geometry_sha256"])
            mesh = str((SOURCE/(spec["scene"]+".navmesh")).relative_to(ROOT))
            geom["navmesh"] = mesh
            geom["source_sha256"][mesh] = spec["mesh_sha256"]
            episode = dict(start_position=trace["positions"][0], start_rotation=geom["tasks"][0]["start_rotation"])
            poses, maps = [], {}
            drift = delta = 0.
            steps = checkpoints(last)
            with simulator(geom, render=True, gpu_device=0, rgbd=True, profile=profile) as sim:
                reset(sim, episode)
                start = sim.get_agent(0).get_state()
                heading = float(quaternion.as_rotation_vector(start.rotation)[1])
                pickle.dump(dict(last=last, camera=camera, native_ap=True, map_steps=steps), worker.stdin, protocol=4)
                frames = sim.get_sensor_observations()
                for step in range(last+1):
                    if step and trace["actions"][step-1] != "stop":
                        frames = sim.step(trace["actions"][step-1])
                    state = sim.get_agent(0).get_state()
                    error = math.dist(state.position, trace["positions"][step])
                    if not error <= 1e-4:
                        raise ValueError(f"Trajectory mismatch {key}/{step}: {error}")
                    drift = max(drift, error)
                    depth, x, z, yaw = observation(state, start, frames["depth"], heading, camera)
                    pickle.dump((step, None, depth, x, z, yaw), worker.stdin, protocol=4)
                    worker.stdin.flush()
                    label, pose, view = pickle.load(worker.stdout)
                    if label != step or (view is not None) != (step in steps):
                        raise ValueError("Out-of-order VLFM frame")
                    delta = max(delta, check_pose(pose, x, z, yaw))
                    poses.append(pose)
                    if view is not None:
                        maps[str(step)] = view
            write(output/(key+".json"), dict(case=key, last=last, poses=poses, maps=maps,
                  max_replay_error_m=drift, max_frame_error_m=delta))
            print(key, last, drift, delta, flush=True)
        pickle.dump(None, worker.stdin, protocol=4)
        worker.stdin.flush()
        if worker.wait() != 0:
            raise RuntimeError("Map worker failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--parts", type=int, default=1)
    parser.add_argument("--index", type=int, default=0)
    capture(parser.parse_args())
