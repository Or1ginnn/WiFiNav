#!/usr/bin/env python3
"""Scale the frozen RSSI comparison over archived Habitat train trajectories."""
import argparse
import gzip
import json
import os
from pathlib import Path
import pickle
import subprocess

import numpy as np

from audit_objectnav_ap_random20 import METADATA_SHA, SOURCE as FINE, TRACE_SHA
from audit_objectnav_ap_receiver import make_scene
from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_known_ap_csi import read
from audit_objectnav_rssi_unknown_map import METHODS, UNKNOWN_CUTOFF, report, summarize
from audit_objectnav_rssi_unknown_transfer import score_task
from objectnav_known_ap_csi import WEAK_DBM

OLDER = ROOT / "runtime/diagnostics/objectnav_vlfm_20261129_version100"
OLDER_META_SHA = "ab967fa7c576d241d620c8ec2d577f6cb8c6d94bb5f7d0d882545c392b3fc143"
OLDER_PAIRS_SHA = "f6c6338bd14b3362d3869a6b051236dce3e084d2e9809a275dbdc0758990d327"
OLDER_TRACES_SHA = "3024ab414273b9e47bf8d2c87aa780c3127b39c183b209d14945fa36a0ebb9be"
PRIOR_SCENES = ("DBBESbk4Y3k", "GsQBY83r3hb", "U3oQjwTuMX8", "g7hUFVNac26",
                "ggNAcMh8JPT", "hWDDQnSDMXb", "j2EJhFEQGCL", "qk9eeNeR4vw", "vDfkYo5VqEQ")
DECISION_STRIDE = 3


def freeze(out):
    from objectnav_floor_protocol import load_scene
    from run_objectnav_eval import VLFM_APEXNAV_PROFILE, VLFM_OFFICIAL_PROFILE
    from run_objectnav_sim_compare import scene_inputs

    fine_meta = verified_json(FINE / "metadata.json", METADATA_SHA)
    old_meta = verified_json(OLDER / "metadata.json", OLDER_META_SHA)
    fine = {(r["scene"], r["source_row"]): r for r in verified_json(FINE / "results.json", TRACE_SHA)}
    pairs = verified_json(OLDER / "pairs.json", OLDER_PAIRS_SHA)
    trace_pins = OLDER / "raw_traces.sha256"
    if digest(trace_pins) != OLDER_TRACES_SHA:
        raise ValueError("Archived trace receipt changed")
    pins = {key: val for val, key in map(str.split, trace_pins.read_text().splitlines())}
    if len(fine) != 48 or len(pairs) != 100 or fine_meta["split"] != "train":
        raise ValueError("Unexpected source cohort")
    layouts = {s["scene"]: (path, s, config) for path, config, s, _ in scene_inputs(old_meta)}
    profiles = {".05": (VLFM_APEXNAV_PROFILE, fine_meta), "native": (VLFM_OFFICIAL_PROFILE, old_meta)}
    for profile, metadata in profiles.values():
        verified_json(profile, metadata["execution_profile_sha256"])
    active_scene = None
    assets = out / "assets"
    assets.mkdir()
    cases = {}
    for pair in sorted(pairs, key=lambda r: (r["scene"], r["source_row"])):
        scene, number = pair["scene"], pair["source_row"]
        key, case = (scene, number), f"{scene}.{number}"
        if scene != active_scene:
            source_geometry, _, _ = load_scene(*layouts[scene], split="train")
            active_scene = scene
        task, = [r for r in source_geometry["tasks"] if r["source_row"] == number]
        floor = source_geometry["floors"][task["floor"]]
        ap, = [p for p in floor["candidates"] if p["id"] == "AP-01"]
        geometry = {**source_geometry, "tasks": [task],
                    "floors": {task["floor"]: {**floor, "candidates": [ap]}}}
        if key in fine:
            track = ".05"
            trace = fine[key]["trace"]
            navigation = fine[key]["navigation"]
            mesh = FINE / f"{scene}.navmesh"
            relative = str(mesh.relative_to(ROOT))
            mesh_sha = fine_meta["meshes"][scene]["sha256"]
            geometry.update(navmesh=relative, source_sha256={**geometry["source_sha256"], relative: mesh_sha})
        else:
            track = "native"
            path = OLDER / f"0.3.0/{case}.json"
            archive = verified_json(path, pins[str(path.relative_to(ROOT))])
            trace = archive["trace"]
            navigation = pair["0.3.0"]
        profile, metadata = profiles[track]
        count = navigation["scored_actions"]
        if (len(trace["positions"]) != len(trace["actions"]) + 1 or not 0 <= count <= len(trace["actions"])
                or task["category"] != pair["category"]):
            raise ValueError("Archived trace and task disagree")
        path = assets / f"{case}.json"
        write(path, {"geometry": geometry, "trace": trace})
        cases[case] = {"scene": scene, "floor": task["floor"], "scored_actions": count,
                       "assets_sha256": digest(path), "mesh": track, "category": task["category"],
                       "profile": str(profile.relative_to(ROOT)), "profile_sha256": metadata["execution_profile_sha256"],
                       "scene_seen_in_guard_design": scene in PRIOR_SCENES}
    if len(cases) != 100 or sum(r["mesh"] == ".05" for r in cases.values()) != 48:
        raise ValueError("Missing archived cases")
    write(out / "manifest.json", {"commit": commit(),
          "source": {"fine_trace_sha256": TRACE_SHA, "native_trace_index_sha256": OLDER_TRACES_SHA,
                     "older_metadata_sha256": OLDER_META_SHA, "fine_metadata_sha256": METADATA_SHA,
                     "older_pairs_sha256": OLDER_PAIRS_SHA, "policy_revision": fine_meta["policy_revision"],
                     "model_receipt_sha256": fine_meta["model_receipt_sha256"]},
          "rules": {"unknown_cutoff": UNKNOWN_CUTOFF, "weak_dbm": WEAK_DBM, "stride": DECISION_STRIDE},
          "cases": cases})


def scene_cases(out, scene):
    manifest = read(out / "manifest.json")
    for case, spec in manifest["cases"].items():
        if spec["scene"] == scene:
            data = verified_json(out / "assets" / f"{case}.json", spec["assets_sha256"])
            yield case, spec, data["geometry"], data["trace"]


def capture(out, scene, gpu, *, allow_empty_map=False):
    import habitat_sim

    from audit_objectnav_frontier_numeric_inputs import capture_module
    from audit_objectnav_rssi_wall_match import candidates_at
    from objectnav_floor_protocol import SingleFloor
    from solve_objectnav_rssi_graph import navigation_mesh_path

    cases = list(scene_cases(out, scene))
    if not cases:
        raise ValueError("Unknown scene")
    directory = out / f"{scene}.capture"
    directory.mkdir()
    replay_map = capture_module().capture_map
    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"],
           "CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    env.pop("LD_PRELOAD", None)
    argv = [os.environ["WIFINAV_VLFM_PYTHON"], str(ROOT / "scripts/audit_objectnav_vlfm_maps.py"),
            "worker", "--export-frontiers"]
    if allow_empty_map:
        argv.append("--allow-empty-map")
    records = {}
    with subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        for case, spec, geometry, trace in cases:
            profile = verified_json(ROOT / spec["profile"], spec["profile_sha256"])
            task, = geometry["tasks"]
            frames = np.asarray(trace["positions"])
            episode = {"start_position": frames[0].tolist(), "start_rotation": task["start_rotation"]}
            steps = [{"step": step} for step in range(0, spec["scored_actions"], DECISION_STRIDE)]
            path = directory / f"{case}.map.jsonl.gz"
            count, drift = replay_map({"case": case, "decisions": steps},
                                      (None, geometry, None, None, episode), trace, profile, gpu, worker, path)
            options, empty_maps = [], 0
            if count:
                finder = habitat_sim.PathFinder()
                if not finder.load_nav_mesh(str(navigation_mesh_path(geometry))):
                    raise ValueError("Unable to load frozen NavMesh")
                floor = geometry["floors"][spec["floor"]]
                config = geometry["config"]
                radius = profile.get("stop_radius_m", config["stop_radius_m"])
                rule = SingleFloor(finder, floor["y"], config["floor_tolerance_m"],
                                   radius, profile["max_actions"])
                with gzip.open(path, "rt") as stream:
                    for index, line in enumerate(stream):
                        step, snapshot = json.loads(line)
                        if step != steps[index]["step"]:
                            raise ValueError("Captured map steps differ from protocol")
                        if not (snapshot["known_free"] or snapshot["known_obstacle"]):
                            empty_maps += 1
                        points = candidates_at(step, snapshot, frames, episode, rule)
                        if points:
                            options.append((step, points))
            records[case] = {"frames": count, "pose_drift_m": drift, "empty_maps": empty_maps, "options": options,
                             "map_sha256": digest(path) if count else None}
            print(case, "frames", count, "decisions", len(options), flush=True)
        pickle.dump(None, worker.stdin, protocol=4)
        worker.stdin.flush()
        if worker.wait() != 0:
            raise RuntimeError("VLFM map worker failed")
    write(directory / "capture.json", {"commit": commit(), "manifest_sha256": digest(out / "manifest.json"),
                                       "gpu_device_id": gpu, "cases": records})


def score(out, scene):
    import drjit as dr

    dr.set_thread_count(2)
    directory = out / f"{scene}.capture"
    capture_path = directory / "capture.json"
    receipt = read(capture_path)
    if receipt["manifest_sha256"] != digest(out / "manifest.json"):
        raise ValueError("Captured maps are from a different manifest")
    cases = list(scene_cases(out, scene))
    if set(receipt["cases"]) != {case for case, *_ in cases}:
        raise ValueError("Missing case from map capture")
    scratch = out / f"{scene}.radio"
    scratch.mkdir()
    world, structure = make_scene(cases[0][2], scratch)
    rows, counts, attempts = [], {}, {}
    for case, spec, geometry, trace in cases:
        recorded = receipt["cases"][case]
        path = directory / f"{case}.map.jsonl.gz"
        if recorded["frames"] and digest(path) != recorded["map_sha256"]:
            raise ValueError("Captured map changed")
        predictions, samples = score_task(world, structure, case, spec, geometry, trace, recorded["options"], path)
        counts[case] = {"frames": recorded["frames"], "pose_drift_m": recorded["pose_drift_m"],
                        "candidates": len(predictions), "packets": sum(sample["received"] for sample in samples)}
        rows.extend(predictions)
        attempts[case] = samples
        print(case, counts[case], flush=True)
    write(scratch / "scores.json", {"commit": commit(), "capture_sha256": digest(capture_path),
                                    "counts": counts, "rows": rows, "attempts": attempts})


def finish(out):
    manifest = read(out / "manifest.json")
    scenes = sorted({r["scene"] for r in manifest["cases"].values()})
    parts = {s: read(out / f"{s}.radio/scores.json") for s in scenes}
    rows = [row for part in parts.values() for row in part["rows"]]
    counts = {case: details for part in parts.values() for case, details in part["counts"].items()}
    if set(counts) != set(manifest["cases"]) or sum(c["candidates"] for c in counts.values()) != len(rows):
        raise ValueError("Inconsistent across-scene completion")
    for s, p in parts.items():
        if p["capture_sha256"] != digest(out / f"{s}.capture/capture.json"):
            raise ValueError("Capture archive changed")
    scores = report(rows)
    for key, selected in (("fine_mesh", [c for c, s in manifest["cases"].items() if s["mesh"] == ".05"]),
                          ("native_mesh", [c for c, s in manifest["cases"].items() if s["mesh"] == "native"])):
        chosen = set(selected)
        scores[key] = report([r for r in rows if r["case"] in chosen])
    scores["first_25_steps"] = summarize([r for r in rows if r["step"] <= 25])
    scored_scenes = [x for x in scores["per_scene"].values() if x["n"]]
    scores["scene_equal"] = {
        method: {stat: float(np.mean([s["methods"][method][stat] / s["n"] for s in scored_scenes]))
                 for stat in ("within_3", "within_5")}
        for method in METHODS}
    write(out / "summary.json", {"commit": commit(), "manifest_sha256": digest(out / "manifest.json"),
                                 "scene_count": len(scenes), "cases": counts, "scores": scores})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "capture", "score", "summary"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene")
    parser.add_argument("--gpu", default=-1, type=int)
    parser.add_argument("--allow-empty-map", action="store_true")
    args = parser.parse_args()
    if args.stage == "freeze":
        freeze(args.output)
    elif args.stage == "capture":
        capture(args.output, args.scene, args.gpu, allow_empty_map=args.allow_empty_map)
    elif args.stage == "score":
        score(args.output, args.scene)
    else:
        finish(args.output)
