#!/usr/bin/env python3
"""Audit detours and run a frozen six-pair VLFM RSSI trial on train scenes."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess

import habitat_sim
import numpy as np

from objectnav_floor_protocol import ROOT, RSSI_STEP_M, SingleFloor, load_scene
from objectnav_rssi_sensor import PointRSSI
from objectnav_vlfm_baseline import VLFM
from run_objectnav_eval import LLVM, RADIO_PYTHON, VLFM_APEXNAV_PROFILE, execute, simulator, summarize, write
from run_objectnav_navmesh_medium import frozen_references
from run_objectnav_navmesh_pilot import digest, read, revision
from run_objectnav_sim_compare import scene_inputs
from solve_objectnav_rssi_graph import audit_floor_graph, build_graph, edge_on_floor, navigation_mesh_path


SOURCE = ROOT / "runtime/diagnostics/objectnav_vlfm_20261129_navmesh5_medium48/results"
SOURCE_HASH = "c3be9ecd92435ba5f1b63edfe2cba1171afcbe5ff40d853a959b4a2b5f75a9e1"
SEED = "wifinav-vlfm-rssi-train-v1"
STEPS = (.01875, .0375)
MATERIAL_M = .25
TRACKS = ("no_signal", "observed_rssi")
MODEL_KEYS = ("policy_revision", "model_receipt_sha256", "pointnav_sha256")


def stable_key(value):
    return sha256(f"{SEED}:{value}".encode()).digest()


def source_inputs():
    file = SOURCE / "metadata.json"
    if digest(file) != SOURCE_HASH:
        raise ValueError("The frozen 48-task development source has changed")
    metadata = read(file)
    rows = {scene["scene"]: (path, config, scene) for path, config, scene, _ in scene_inputs(metadata)
            if scene["scene"] in metadata["meshes"]}
    if len(rows) != 6 or metadata["split"] != "train":
        raise ValueError("Expected exactly six train scenes")
    return metadata, rows


def prepare(batch):
    frozen, inputs = source_inputs()
    profile = read(VLFM_APEXNAV_PROFILE)
    model = VLFM.metadata(profile["camera"])
    if any(model[k] != frozen[k] for k in MODEL_KEYS) or (
            digest(VLFM_APEXNAV_PROFILE) != frozen["execution_profile_sha256"]):
        raise ValueError("Model or profile has changed since the source batch")
    batch.mkdir(parents=True)
    manifest = {"execution_commit": revision(), "source_sha256": SOURCE_HASH, "split": "train",
                "seed": SEED, "profile": profile, "profile_sha256": digest(VLFM_APEXNAV_PROFILE),
                "sampling_steps_m": STEPS, "material_m": MATERIAL_M, "scenes": {}, **model}
    for name, (path, config, scene) in sorted(inputs.items()):
        geometry, source, _ = load_scene(path, scene, config, split="train")
        mesh = SOURCE / f"{name}.navmesh"
        mesh_key = str(mesh.relative_to(ROOT))
        geometry["navmesh"] = mesh_key
        geometry["source_sha256"][mesh_key] = frozen["meshes"][name]["sha256"]
        geometry["config"] = {**geometry["config"], "stop_radius_m": profile["stop_radius_m"]}
        geometry["floors"] = {
            key: {**floor, "candidates": [ap for ap in floor["candidates"] if ap["id"] == "AP-01"]}
            for key, floor in geometry["floors"].items()
        }
        if any(len(floor["candidates"]) != 1 for floor in geometry["floors"].values()):
            raise ValueError(f"Missing frozen AP-01 for {name}")
        tasks = {t["source_row"]: t for t in geometry["tasks"]}
        selected = sorted(tasks, key=lambda row: stable_key(f"{name}:{row}"))[:2]
        if len(selected) != 2:
            raise ValueError(f"Expected two fixed CPU diagnostic tasks in {name}")
        finder = habitat_sim.PathFinder()
        witnesses = []
        for row, _, episode, rule, views, bounds in frozen_references(
                finder, SOURCE, frozen, name, geometry, source, profile):
            if row not in selected:
                continue
            start = episode["start_position"]
            route = rule.shortest(start, views)
            if route is None or not rule.on_floor(route.points):
                raise ValueError(f"No certified fixed STOP witness in {name}:{row}")
            coords = np.asarray(route.points, dtype=float).tolist()
            witnesses.append({**tasks[row], "route_xyz": coords,
                              "reference_m": sum(math.dist(a, b) for a, b in zip(coords, coords[1:])),
                              "reference_bounds": bounds})
        if {t["source_row"] for t in witnesses} != set(selected):
            raise ValueError(f"Missing prepared geometry: {name}")
        geometry["tasks"] = witnesses
        target = batch / f"{name}.geometry.json"
        write(target, geometry)
        manifest["scenes"][name] = {"geometry_sha256": digest(target), "mesh_sha256": digest(mesh),
                                    "rows": selected}
    write(batch / "manifest.json", manifest)
    print(f"Prepared {sum(len(s['rows']) for s in manifest['scenes'].values())} train CPU diagnostics", flush=True)


def get_manifest(batch):
    manifest = read(batch / "manifest.json")
    if (manifest["execution_commit"] != revision() or manifest["source_sha256"] != SOURCE_HASH
            or manifest["split"] != "train" or manifest["profile_sha256"] != digest(VLFM_APEXNAV_PROFILE)
            or manifest["profile"] != read(VLFM_APEXNAV_PROFILE) or habitat_sim.__version__ != "0.3.0"):
        raise ValueError("Frozen pilot identity changed")
    return manifest


def scene_geometry(batch, manifest, name):
    path = batch / f"{name}.geometry.json"
    if digest(path) != manifest["scenes"][name]["geometry_sha256"]:
        raise ValueError(f"Changed scene geometry: {name}")
    geometry = read(path)
    if geometry["split"] != "train" or not geometry["source_ref"].startswith("hm3d_v0.2/train/"):
        raise ValueError("This pilot only accepts development scenes")
    return path, geometry


def radio_env():
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": ""}
    if LLVM.is_file():
        env.setdefault("DRJIT_LIBLLVM_PATH", str(LLVM))
    return env


def run_radio(script, *arguments):
    subprocess.run([str(RADIO_PYTHON), str(ROOT / "scripts" / script), *map(str, arguments)],
                   cwd=ROOT, env=radio_env(), check=True)


def diagnose(batch, manifest, name):
    path, geometry = scene_geometry(batch, manifest, name)
    graph_path = batch / f"{name}.graph.json"
    graph = audit_floor_graph(geometry, build_graph(geometry))
    graph.update(geometry_sha256=digest(path), execution_commit=manifest["execution_commit"])
    write(graph_path, graph)
    finder = habitat_sim.PathFinder()
    if not finder.load_nav_mesh(str(navigation_mesh_path(geometry))):
        raise ValueError(f"Cannot reopen certified geometry: {name}")
    by_row = {str(t["source_row"]): t for t in geometry["tasks"]}
    evidence = {key: [] for key in by_row}
    for index, step in enumerate(STEPS):
        ref_path = batch / f"{name}.reference{index}.json"
        run_radio("solve_objectnav_rssi_graph.py", "--geometry", path, "--graph", graph_path,
                  "--rssi-step-m", step, "--verify-optimum", "--output", ref_path)
        reference = read(ref_path)
        for key, per_ap in reference["tasks"].items():
            entry = per_ap["AP-01"]
            floor_y = geometry["floors"][by_row[key]["floor"]]["y"]
            tolerance = geometry["config"]["floor_tolerance_m"]
            route = entry["route_xyz"]
            original = by_row[key]["route_xyz"]
            if (math.dist(route[0], original[0]) > 1e-4 or math.dist(route[-1], original[-1]) > 1e-4
                    or not edge_on_floor(route, lambda p: finder.snap_point(np.asarray(p, dtype=np.float32)),
                                         floor_y, tolerance, step_m=.0046875)):
                raise ValueError(f"Alternative route changed endpoints or left the audited floor: {name}:{key}")
            fields = ("length_m", "weak_length_m", "outage_length_m", "longest_outage_m")
            profiles = [entry[k] for k in ("baseline_profile", "profile")]
            if not all(p["available"] for p in profiles):
                raise ValueError(f"Missing radio evidence: {name}:{key}")
            evidence[key].append({"step_m": step, "geometric": {k: profiles[0][k] for k in fields},
                                  "alternative": {k: profiles[1][k] for k in fields}})
    rows = []
    for key, values in evidence.items():
        saving = min(v["geometric"]["outage_length_m"] - v["alternative"]["outage_length_m"] for v in values)
        rows.append({"source_row": int(key), "category": by_row[key]["category"], "evidence": values,
                     "severe_saving_m": saving, "material": saving >= MATERIAL_M})
    write(batch / f"{name}.diagnosis.json", rows)
    print(name, [(r["source_row"], round(r["severe_saving_m"], 3)) for r in rows], flush=True)


def select(batch, manifest):
    rows = []
    selected = {}
    for name, info in manifest["scenes"].items():
        evidence = read(batch / f"{name}.diagnosis.json")
        if len(evidence) != 2 or {r["source_row"] for r in evidence} != set(info["rows"]):
            raise ValueError(f"Missing paired CPU evidence for {name}")
        chosen = min(evidence, key=lambda r: (-int(r["material"]),
                                             -r["severe_saving_m"] if r["material"] else 0.,
                                             stable_key(f"{name}:{r['source_row']}")))
        selected[name] = chosen["source_row"]
        rows.extend({"scene": name, "online": row is chosen, **row} for row in evidence)
    write(batch / "diagnosis.json", {"manifest_sha256": digest(batch / "manifest.json"), "rows": rows,
                                     "material": sum(r["material"] for r in rows), "selected": selected})
    print("Online case keys", selected, flush=True)


def verification_inputs(batch, manifest, name):
    path, geometry = scene_geometry(batch, manifest, name)
    diagnosis = read(batch / "diagnosis.json")
    if diagnosis["manifest_sha256"] != digest(batch / "manifest.json"):
        raise ValueError("Offline selection belongs to a different batch")
    row = diagnosis["selected"][name]
    task, = (t for t in geometry["tasks"] if t["source_row"] == row)
    _, inputs = source_inputs()
    source_path, config, scene = inputs[name]
    _, source, _ = load_scene(source_path, scene, config, split="train")
    if scene["source_ref"] != geometry["source_ref"]:
        raise ValueError("Source episode scene changed")
    episode = {**source["episodes"][row], "start_position": task["route_xyz"][0]}
    return path, geometry, task, source, episode


def task_rules(sim, geometry, task, source, profile):
    tolerance = geometry["config"]["floor_tolerance_m"]
    rule = SingleFloor(sim.pathfinder, geometry["floors"][task["floor"]]["y"], tolerance,
                       profile["stop_radius_m"], profile["max_actions"])
    goals = source["goals_by_category"][f'{Path(geometry["source_ref"]).name}_{task["category"]}']
    return rule, rule.viewpoints(goals)


def capture(batch, manifest, name):
    model = VLFM.metadata(manifest["profile"]["camera"])
    if any(model[k] != manifest[k] for k in MODEL_KEYS):
        raise ValueError("VLFM weights changed")
    path, geometry, task, source, episode = verification_inputs(batch, manifest, name)
    profile = manifest["profile"]
    tracks = TRACKS if stable_key(name)[0] % 2 == 0 else tuple(reversed(TRACKS))
    identity = digest(batch / "diagnosis.json")
    with simulator(geometry, render=True, gpu_device=0, rgbd=True, profile=profile) as sim, \
            PointRSSI(RADIO_PYTHON, path, radio_env()) as sensor:
        rule, views = task_rules(sim, geometry, task, source, profile)
        for track in tracks:
            target = batch / f"{name}.{track}.json"
            if target.exists():
                row = read(target)
                if row["diagnosis_sha256"] != identity or row["track"] != track or row["scene"] != name:
                    raise ValueError("Existing result belongs to another batch")
                continue
            aware = track == "observed_rssi"
            policy = VLFM(camera=profile["camera"], rssi_frontiers=aware)
            mapping = (lambda pose: sensor.sample(task["floor"], pose)) if aware else None
            sim.seed(0)
            try:
                trace = execute(sim, episode, rule, task, policy, mapping=mapping, trace_target=True)
            finally:
                policy.close()
            trace["radio_events"] = policy.radio_events
            score = rule.score(episode["start_position"], views, task["reference_bounds"], trace)
            row = {"scene": name, "track": track, "diagnosis_sha256": identity,
                   "navigation": score, "trace": trace}
            partial = target.with_suffix(".partial")
            write(partial, row)
            partial.rename(target)
            print(name, track, score["termination"], len(trace["actions"]),
                  len(trace["radio_events"]), flush=True)


def score_scene(batch, name, rows, tracks, diagnosis_hash, profile, inputs):
    path, geometry, task, source, episode = inputs
    with simulator(geometry, render=False, gpu_device=0, profile=profile) as sim:
        rule, views = task_rules(sim, geometry, task, source, profile)
        for row, track in zip(rows, tracks):
            trace, score = row["trace"], row["navigation"]
            if (row["scene"] != name or row["track"] != track or row["diagnosis_sha256"] != diagnosis_hash
                    or trace["source_row"] != task["source_row"] or score["termination"] == "incomplete"):
                raise ValueError(f"Invalid completed trajectory: {name}/{track}")
            observed = trace["observed_rssi_samples"] + trace["observed_rssi_missing"]
            if observed != (len(trace["actions"]) if track == "observed_rssi" else 0):
                raise ValueError(f"RSSI telemetry disagrees with the designated track: {name}/{track}")
            replay = execute(sim, episode, rule, task, actions=trace["actions"])
            if (any(replay[k] != trace[k] for k in ("actions", "positions", "collisions"))
                    or rule.score(episode["start_position"], views, task["reference_bounds"], replay) != score):
                raise ValueError(f"CPU execution/score differs from closed loop: {name}/{track}")
    prefixes = []
    for row in rows:
        prefix = row["navigation"]["scored_actions"]
        prefixes.append({**row, "trace": {**row["trace"], "actions": row["trace"]["actions"][:prefix],
                                        "positions": row["trace"]["positions"][:prefix + 1]}})
    prefix_path = batch / f"{name}.prefixes.json"
    radio_path = batch / f"{name}.scored.json"
    write(prefix_path, prefixes)
    run_radio("score_objectnav_trace.py", "--geometry", path, "--navigation", prefix_path,
              "--rssi-step-m", RSSI_STEP_M, "--output", radio_path)
    radio_rows = read(radio_path)
    if len(radio_rows) != len(rows):
        raise ValueError(f"Incomplete post-hoc radio profile: {name}")
    for row, with_radio in zip(rows, radio_rows):
        radio = with_radio["communication"]
        if (with_radio["track"] != row["track"] or not radio["available"]
                or abs(radio["length_m"] - row["navigation"]["length_m"]) > .002):
            raise ValueError(f"Invalid post-hoc radio profile: {name}/{row['track']}")
        row["communication"] = radio


def score(batch, manifest):
    pairs = []
    all_rows = []
    diagnosis_hash = digest(batch / "diagnosis.json")
    for name in manifest["scenes"]:
        rows = [read(batch / f"{name}.{track}.json") for track in TRACKS]
        score_scene(batch, name, rows, TRACKS, diagnosis_hash, manifest["profile"],
                    verification_inputs(batch, manifest, name))
        all_rows.extend(rows)
        pairs.append(rows)
    common = [pair for pair in pairs if all(r["navigation"]["success"] for r in pair)]
    by_track = {t: summarize([r for r in all_rows if r["track"] == t]) for t in TRACKS}
    categories = Counter((pair[0]["navigation"]["success"], pair[1]["navigation"]["success"]) for pair in pairs)
    summary = {
        "pairs": len(pairs), "whole": by_track, "cpu_replayed": len(all_rows),
        "common_success": {t: summarize([r for pair in common for r in pair if r["track"] == t])
                           for t in TRACKS} if common else None,
        "success_pairs": {f"{a}{b}": categories[(a, b)] for a in (0, 1) for b in (0, 1)},
        "different_actions": sum(pair[0]["trace"]["actions"] != pair[1]["trace"]["actions"] for pair in pairs),
        "reorders": sum(len(pair[1]["trace"]["radio_events"]) for pair in pairs),
        "promotions_selected": sum(e["promoted_xy"] == e["selected_xy"] for pair in pairs
                                   for e in pair[1]["trace"]["radio_events"]),
    }
    write(batch / "results.json", all_rows)
    write(batch / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "diagnose", "select", "capture", "score"))
    parser.add_argument("--batch", required=True, type=Path)
    parser.add_argument("--scene")
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents:
        parser.error("--batch must be inside project runtime")
    if args.phase == "prepare":
        prepare(batch)
    else:
        manifest = get_manifest(batch)
        if args.phase in ("diagnose", "capture"):
            if args.scene not in manifest["scenes"]:
                parser.error("Select one of the frozen train scenes")
            phase = diagnose if args.phase == "diagnose" else capture
            phase(batch, manifest, args.scene)
        else:
            phase = select if args.phase == "select" else score
            phase(batch, manifest)


if __name__ == "__main__":
    main()
