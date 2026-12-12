"""Freeze scene-disjoint splits, replay raw robot-frame frontiers and score exact queries."""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import shutil
import subprocess

import numpy as np

from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from freeze_objectnav_rssi_anchor_holdout import DEVELOPMENT, MANIFEST_SHA, freeze as freeze_external
from objectnav_robot_ap import action_odometry

SEED = "robot-frontier-cnn-pilot-01"
PREVIOUS_TEST = "DYehNKdT76V GLAQ4DNUx5U eF36g7L6Z9M k1cupFYWXJ6 svBbv1Pavdk zt1RVoi7PcG".split()
LIMIT = 72
STRIDE = 3


def freeze(out):
    out.mkdir()
    external = out / "external"
    external.mkdir()
    freeze_external(external, excluded=PREVIOUS_TEST, scene_count=3, task_count=2, seed=SEED)
    dev = verified_json(DEVELOPMENT, MANIFEST_SHA)
    external_manifest = external / "manifest.json"
    test = json.loads(external_manifest.read_text())
    def rank(key):
        return hashlib.sha256(f"{SEED}/{key}".encode()).digest()
    scenes = sorted({r["scene"] for r in dev["cases"].values()}, key=rank)
    cases = {}
    for scene in scenes[:10]:
        keys = sorted((k for k,v in dev["cases"].items() if v["scene"] == scene), key=rank)
        for k in keys[:2]:
            cases[k] = dict(dev["cases"][k], split="train" if scene in scenes[:8] else "calibration",
                            asset=str((DEVELOPMENT.parent / "assets" / f"{k}.json").relative_to(ROOT)))
    for k, v in test["cases"].items():
        cases[k] = dict(v, split="test", asset=str((external / "assets" / f"{k}.json").relative_to(ROOT)))
    assert not set(scenes + PREVIOUS_TEST) & {v["scene"] for v in test["cases"].values()}
    write(out/"manifest.json", dict(commit=commit(), seed=SEED, limit=LIMIT, stride=STRIDE,
          dev_sha=MANIFEST_SHA, external_sha=digest(external_manifest), cases=cases))


PILOT = ROOT / "runtime/diagnostics/robot_frontier_cnn_20261208/run01"
PILOT_SHA = "39829d4a5b61889ec765c3ae40da34ab0e0a0da4d33bda2524fed360da7e4068"


def freeze_scale(out):
    out.mkdir()
    previous = verified_json(PILOT / "manifest.json", PILOT_SHA)
    cases = {}
    for case, spec in previous["cases"].items():
        hashes = {}
        for suffix in ("rx.json", "labels.json", "maps.gz", "eval.json"):
            name = f"{case}.{suffix}"
            shutil.copyfile(PILOT / name, out / name)
            hashes[name] = digest(out / name)
        cases[case] = dict(spec, reused=True, artifact_sha256=hashes)
    held = {v["scene"] for v in cases.values() if v["split"] != "train"}
    dev = verified_json(DEVELOPMENT, MANIFEST_SHA)
    for case, spec in sorted(dev["cases"].items()):
        if case not in cases and spec["scene"] not in held:
            asset = DEVELOPMENT.parent / "assets" / f"{case}.json"
            cases[case] = dict(spec, split="train", limit=180, asset=str(asset.relative_to(ROOT)))
    external = out / "external"
    external.mkdir()
    freeze_external(external, excluded=set(PREVIOUS_TEST) | held, scene_count=4,
                    task_count=3, seed="robot-frontier-scale-5k-external-v1")
    fresh_manifest = external / "manifest.json"
    for case, spec in json.loads(fresh_manifest.read_text())["cases"].items():
        if case in cases or spec["scene"] in {v["scene"] for v in cases.values() if v["split"] != "fresh"}:
            raise ValueError("External scene overlaps a previous split")
        cases[case] = dict(spec, split="fresh", asset=str((external/"assets"/f"{case}.json").relative_to(ROOT)))
    write(out/"manifest.json", dict(commit=commit(), cases=cases, stride=STRIDE,
          original_sha=PILOT_SHA, dev_sha=MANIFEST_SHA, fresh_sha=digest(fresh_manifest), training_count=5000,
          sampling="all original train samples plus fixed-seed uniform draw of eligible new training rows"))


def freeze_distance_holdout(out, *, transformer=False):
    old = verified_json(PILOT.parent/"scale01/manifest.json",
                        "1b90e407c3978c9788921d68aba38bdd76f82560138c2df20a2812588ecc8786")
    blocked = set(PREVIOUS_TEST) | {v["scene"] for v in old["cases"].values()}
    out.mkdir()
    external = out/"external"
    external.mkdir()
    if transformer:
        prior = verified_json(PILOT.parent/"distance_holdout01/manifest.json",
                              "0af46dd87036553c097d56e7342773412ce774e6bcb49e370dab4cc94342734b")
        blocked.update(v["scene"] for v in prior["cases"].values())
    freeze_external(external, excluded=blocked, scene_count=6 if transformer else 8, task_count=6,
                    seed="wifinav-two-layer-01" if transformer else "wifinav-distance-prior-01")
    source = external/"manifest.json"
    cases = {k:dict(v, split="new",asset=str((external/"assets"/f"{k}.json").relative_to(ROOT)))
             for k,v in json.loads(source.read_text())["cases"].items()}
    write(out/"manifest.json",dict(commit=commit(),cases=cases,external_sha=digest(source),
                                  limit=LIMIT,stride=STRIDE))


def inputs(out, case):
    spec = json.loads((out/"manifest.json").read_text())["cases"][case]
    asset = verified_json(ROOT/spec["asset"], spec["assets_sha256"])
    return spec, asset["geometry"], asset["trace"]


def capture(out, cases, *, read_case=inputs, gpu_device=-1, tolerance=.35):
    from objectnav_vlfm_baseline import normalize_depth
    from run_objectnav_eval import simulator, reset
    from solve_objectnav_rssi_graph import navigation_mesh_path
    import habitat_sim
    from audit_objectnav_robot_ap import basis
    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"]}
    env.pop("LD_PRELOAD", None)
    cmd = [env["WIFINAV_VLFM_PYTHON"], str(ROOT/"scripts/audit_objectnav_vlfm_maps.py"),
           "worker", "--export-frontiers", "--allow-empty-map"]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as worker:
        for case in cases:
            spec, geom, trace = read_case(out, case)
            profile = verified_json(ROOT/spec["profile"], spec["profile_sha256"])
            camera = profile["camera"]
            last = min(spec.get("limit", LIMIT), max(0, spec["scored_actions"]-1))
            poses = list(action_odometry(trace["actions"][:last]))
            rotation = geom["tasks"][0]["start_rotation"]
            angle = 2*math.atan2(rotation[1], rotation[3])
            start = np.array(trace["positions"][0])
            transform = basis(angle)
            finder = habitat_sim.PathFinder()
            assert finder.load_nav_mesh(str(navigation_mesh_path(geom)))
            checks, drift = [], []
            with simulator(geom, render=True, gpu_device=gpu_device, rgbd=True, profile=profile) as sim, gzip.open(out/f"{case}.maps.gz","xt") as sink:
                reset(sim, {"start_position":start.tolist(), "start_rotation":rotation})
                pickle.dump(dict(last=last,camera=camera,heading=0.,start_xz=[0.,0.],
                                 map_steps=list(range(0,last+1,STRIDE))), worker.stdin, protocol=4)
                for i,(forward,left,yaw) in enumerate(poses):
                    obs = sim.step(trace["actions"][i-1]) if i else sim.get_sensor_observations()
                    physical = np.array(sim.get_agent(0).get_state().position)
                    if np.linalg.norm(physical-np.array(trace["positions"][i])) > .001:
                        raise ValueError(f"Archive replay differs {case}/{i}")
                    drift.append(float(np.linalg.norm(start[[0,2]] + [forward,left] @ transform - physical[[0,2]])))
                    depth = np.asarray(obs["depth"],dtype=np.float32)
                    norm = normalize_depth(depth,camera["depth_min_m"],camera["depth_max_m"])
                    pickle.dump((i, depth.tobytes(), norm.tobytes(), -left, -forward, yaw), worker.stdin,protocol=4)
                    worker.stdin.flush()
                    if i % STRIDE:
                        continue
                    step, view = pickle.load(worker.stdout)
                    assert step == i
                    sink.write(json.dumps([i,[forward,left],view], separators=(",",":"))+"\n")
                    for n, xy in enumerate(view["frontier_xy"]):
                        x,z = start[[0,2]] + np.array(xy) @ transform
                        xyz = [x, geom["floors"][spec["floor"]]["y"], z]
                        # Only the evaluator has the NavMesh. Keep the exact horizontal query.
                        checks.append([i,n,xyz,bool(finder.is_navigable(np.array(xyz),tolerance))])
            write(out/f"{case}.eval.json", dict(checks=checks,max_drift=max(drift),last=last))
            print(case, len(checks), "raw", flush=True)
        pickle.dump(None,worker.stdin,protocol=4)
        worker.stdin.flush()
        if worker.wait():
            raise RuntimeError("map worker failed")


def radio(out,cases, csi_output=None):
    from audit_objectnav_ap_receiver import make_scene, simulate, WAVELENGTH
    from audit_objectnav_wireless_reception import MAX_INTERACTIONS
    import drjit as dr
    dr.set_thread_count(2)
    scene = inputs(out,cases[0])[0]["scene"]
    scratch = (csi_output or out)/f"{scene}.radio"
    scratch.mkdir()
    world,structure = make_scene(inputs(out,cases[0])[1],scratch)
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])
    for case in cases:
        spec,geom,trace = inputs(out,case)
        ev = json.loads((out/f"{case}.eval.json").read_text())
        def ray(xyz, offsets):
            return simulate(world,structure,geom,dict(spec,case=case),np.array(xyz),offsets,
                            max_interactions=MAX_INTERACTIONS,deterministic=True,consolidate_rays=True)
        poses = np.array(list(action_odometry(trace["actions"][:ev["last"]])))
        steps = np.arange(0,len(poses),STRIDE)
        q = geom["tasks"][0]["start_rotation"]
        heading = 2*math.atan2(q[1],q[3]) + poses[steps,2]
        right = np.column_stack([np.cos(heading),np.sin(heading)])
        forward = np.column_stack([-np.sin(heading),np.cos(heading)])
        offsets = (right[:,None,:]*sides[None,:,:1] + forward[:,None,:]*sides[None,:,1:])*WAVELENGTH/4
        _,packets,_ = ray(np.array(trace["positions"])[steps],offsets)
        history = [[int(i),poses[i,:2].tolist(),p[0] if p is not None else None] for i,p in zip(steps,packets)]
        if csi_output:
            original = json.loads((out/f"{case}.rx.json").read_text())
            if len(original) != len(history):
                raise ValueError("Replay packet schedule differs")
            angles = np.arange(360)*np.pi/180
            directions = np.column_stack((np.cos(angles),np.sin(angles)))
            # Body frame: forward and left from the signed right/forward array grid.
            body_offsets = np.column_stack((sides[:,1],-sides[:,0]))*WAVELENGTH/4
            steering = np.exp(2j*np.pi/WAVELENGTH * (body_offsets @ directions.T))
            samples = []
            maximum_error = 0.
            availability_differences = 0
            for expected, row, packet in zip(original,history,packets):
                if expected[:2] != row[:2]:
                    raise ValueError(f"Replay mismatch at {case}/{row[0]}")
                bearing = None
                availability_differences += (expected[2] is None) != (packet is None)
                error = None if expected[2] is None or packet is None else abs(expected[2]-row[2])
                if error is not None:
                    maximum_error = max(maximum_error,error)
                if error is not None and error <= 1e-4:
                    power = np.mean(abs(steering.conj().T @ packet[1])**2,axis=1)
                    bearing = float(angles[np.argmax(power)] + poses[row[0],2])
                samples.append([row[0],row[1],bearing,expected[2] is not None])
            write(csi_output/f"{case}.csi.json",dict(samples=samples,max_db_error=maximum_error,availability_differences=availability_differences))
            continue
        write(out/f"{case}.rx.json",history)
        points = sorted({tuple(xyz) for _,_,xyz,ok in ev["checks"] if ok})
        truth = {}
        for i in range(0,len(points),64):
            chunk = points[i:i+64]
            _,_,label = ray(chunk,np.broadcast_to(sides*WAVELENGTH/4,(len(chunk),4,2)))
            truth.update((p,e["clean_dbm"]) for p,e in zip(chunk,label))
        rows = []
        for step,n,xyz,ok in ev["checks"]:
            value = truth.get(tuple(xyz))
            reason = "off_mesh" if not ok else ("no_path" if value is None else "ok")
            rows.append([step,n,value,reason])
        write(out/f"{case}.labels.json",rows)
        print(case,len(points),"unique label queries",flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=["freeze","freeze-scale","freeze-distance","freeze-transformer","capture","radio","csi"])
    p.add_argument("output",type=Path)
    p.add_argument("scene",nargs="?")
    p.add_argument("--csi-output", type=Path)
    a = p.parse_args()
    out = a.output.resolve()
    if a.stage == "freeze":
        freeze(out)
    elif a.stage == "freeze-scale":
        freeze_scale(out)
    elif a.stage in ("freeze-distance","freeze-transformer"):
        freeze_distance_holdout(out, transformer=a.stage == "freeze-transformer")
    elif a.stage == "csi":
        cases = [k for k,v in json.loads((out/"manifest.json").read_text())["cases"].items() if v["scene"]==a.scene]
        if not a.csi_output or not cases:
            p.error("CSI replay requires a scene and output directory")
        radio(out,cases,a.csi_output)
    else:
        cases = [k for k,v in json.loads((out/"manifest.json").read_text())["cases"].items() if v["scene"]==a.scene and not v.get("reused")]
        if not cases:
            raise ValueError("unknown scene")
        (capture if a.stage=="capture" else radio)(out,cases)
