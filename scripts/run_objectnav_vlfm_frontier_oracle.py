#!/usr/bin/env python3
"""Compare frozen VLFM against the same policy with simulator frontier RSSI."""
import argparse
import json
from pathlib import Path

import habitat_sim
import quaternion

from export_ap_review_topdown import topdown_slice
from objectnav_floor_protocol import ROOT
from objectnav_rssi_sensor import PointRSSI
from objectnav_vlfm_baseline import VLFM
from objectnav_vlfm_rssi import CANDIDATES, COVERED_DBM, MAX_VISUAL_GAP, SEVERE_DBM, promotion_index
from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE, execute, simulator, summarize, write
from run_objectnav_navmesh_pilot import digest, read, revision
from run_objectnav_vlfm_rssi_diagnostic import MAX_SNAP_M, offline_endpoints, world_xz
from run_objectnav_vlfm_rssi_pilot import MODEL_KEYS, radio_env, score_scene, task_rules, verification_inputs
from solve_objectnav_rssi_graph import navigation_mesh_path


PARENT = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_pilot_20261130_v2/results"
PARENT_HASHES = {
    "manifest.json": "90869df760ccb389207dd817ed66cea0b4690535662f5c1432b92e254dcda878",
    "diagnosis.json": "b8ed355d3b344627055265af48e04c48349c8e8274564b73371e73a4dd73296f",
}
TRACKS = ("no_signal", "frontier_oracle")
RULE = {"candidates": CANDIDATES, "severe_dbm": SEVERE_DBM, "covered_dbm": COVERED_DBM,
        "max_visual_gap": MAX_VISUAL_GAP, "max_snap_m": MAX_SNAP_M}


def identity():
    if any(digest(PARENT / file) != expected for file, expected in PARENT_HASHES.items()):
        raise ValueError("Frozen development selection or geometry manifest changed")
    parent = read(PARENT / "manifest.json")
    selected = read(PARENT / "diagnosis.json")["selected"]
    profile = read(VLFM_APEXNAV_PROFILE)
    model = VLFM.metadata(profile["camera"])
    if (parent["split"] != "train" or len(selected) != 6 or selected.keys() != parent["scenes"].keys()
            or profile != parent["profile"] or digest(VLFM_APEXNAV_PROFILE) != parent["profile_sha256"]
            or habitat_sim.__version__ != "0.3.0" or any(model[k] != parent[k] for k in MODEL_KEYS)):
        raise ValueError("Frozen VLFM, Habitat or task protocol changed")
    manifest = {"execution_commit": revision(), "parent_sha256": PARENT_HASHES, "cases": selected,
                "profile_sha256": parent["profile_sha256"], "tracks": list(TRACKS), "rule": RULE,
                "habitat_sim": habitat_sim.__version__, **model}
    return parent, manifest


def candidate_readings(rule, sensor, task, episode, position, robot_xy, points):
    if not 1 <= len(points) <= CANDIDATES:
        raise ValueError("Query must contain one to three current VLFM frontiers")
    decision = {"robot_xy": robot_xy, "candidates": [{"xy": xy} for xy in points]}
    offline_endpoints(decision, rule, sensor, task["floor"], episode, position)
    return [c["offline_endpoint_dbm"] for c in decision["candidates"]]


def check_decision(decision, aware):
    candidates = decision["candidates"]
    if not candidates:
        return None
    readings = [c["oracle_dbm"] for c in candidates]
    index = promotion_index([c["visual_score"] for c in candidates], readings.__getitem__)
    if decision["promoted_index"] != (index if aware else None):
        raise ValueError("Recorded ranking does not match the frozen rule")
    return index


def capture(batch, parent, name, track):
    path, geometry, task, source, episode = verification_inputs(PARENT, parent, name)
    profile = parent["profile"]
    aware = track == "frontier_oracle"
    with simulator(geometry, render=True, gpu_device=0, rgbd=True, profile=profile) as sim, \
            PointRSSI(RADIO_PYTHON, path, radio_env()) as sensor:
        rule, views = task_rules(sim, geometry, task, source, profile)

        def query(robot_xy, points):
            return candidate_readings(rule, sensor, task, episode, sim.get_agent(0).get_state().position,
                                      robot_xy, points)

        policy = VLFM(camera=profile["camera"], rssi_diagnostics=True, frontier_rssi=query if aware else None)
        sim.seed(0)
        try:
            trace = execute(sim, episode, rule, task, policy, trace_target=True)
        finally:
            policy.close()
        score = rule.score(episode["start_position"], views, task["reference_bounds"], trace)
        opportunities = 0
        decisions = policy.radio_decisions
        for decision in decisions:
            candidates = decision["candidates"]
            if not aware and candidates:
                readings = candidate_readings(rule, sensor, task, episode, trace["positions"][decision["step"]],
                                              decision["robot_xy"], [c["xy"] for c in candidates])
                for candidate, reading in zip(candidates, readings):
                    candidate["oracle_dbm"] = reading
            opportunities += check_decision(decision, aware) is not None
        trace["radio_events"] = policy.radio_events
        if aware and opportunities != len(policy.radio_events):
            raise ValueError("Promotion event count differs from candidate evidence")
        row = {"scene": name, "track": track, "category": task["category"], "floor": task["floor"],
               "diagnosis_sha256": PARENT_HASHES["diagnosis.json"], "batch_sha256": digest(batch / "manifest.json"),
               "navigation": score, "trace": trace, "frontier_decisions": decisions,
               "opportunities": opportunities}
        target = batch / f"{name}.{track}.json"
        partial = target.with_suffix(".partial")
        write(partial, row)
        partial.rename(target)
        print(name, track, score["termination"], len(trace["actions"]), f"opportunities={opportunities}", flush=True)


def compare(baseline, aware):
    before, after = (row["trace"]["actions"] for row in (baseline, aware))
    common = next((i for i, (a, b) in enumerate(zip(before, after)) if a != b), min(len(before), len(after)))
    orig = {d["step"]: d for d in baseline["frontier_decisions"]}
    changed = [d["step"] for d in aware["frontier_decisions"] if d["step"] <= common
               and d["step"] in orig and d["selected_xy"] != orig[d["step"]]["selected_xy"]]
    events = aware["trace"]["radio_events"]
    points = [c for d in aware["frontier_decisions"] for c in d["candidates"]]
    return {"scene": baseline["scene"], "source_row": baseline["trace"]["source_row"],
            "category": baseline["category"], "baseline_opportunities": baseline["opportunities"],
            "oracle_exploration_decisions": len(aware["frontier_decisions"]),
            "frontiers_queried": len(points), "frontiers_with_rssi": sum(c["oracle_dbm"] is not None for c in points),
            "promotions": len(events), "promoted_selected": sum(e["promoted_xy"] == e["selected_xy"] for e in events),
            "different_actions": before != after, "identical_poses": baseline["trace"]["positions"] == aware["trace"]["positions"],
            "shared_action_prefix": common, "shared_prefix_changed_frontier_steps": changed}


def score(batch, parent, cases):
    all_rows, comparisons, maps = [], [], {}
    batch_hash = digest(batch / "manifest.json")
    for name in cases:
        inputs = verification_inputs(PARENT, parent, name)
        _, geometry, task, _, episode = inputs
        rows = [read(batch / f"{name}.{track}.json") for track in TRACKS]
        if any(row["batch_sha256"] != batch_hash for row in rows):
            raise ValueError(f"Wrong run identity for {name}")
        score_scene(batch, name, rows, TRACKS, PARENT_HASHES["diagnosis.json"], parent["profile"], inputs)
        all_rows.extend(rows)
        comparisons.append(compare(*rows))
        mesh = navigation_mesh_path(geometry)
        finder = habitat_sim.PathFinder()
        if not finder.load_nav_mesh(str(mesh)):
            raise ValueError(f"Could not reopen the audited navmesh for {name}")
        topdown, _ = topdown_slice(finder, geometry["floors"][task["floor"]]["y"],
                                   geometry["config"]["floor_tolerance_m"])
        x, y, z, w = episode["start_rotation"]
        angle = float(quaternion.as_rotation_vector(quaternion.quaternion(w, x, y, z))[1])
        maps[name] = {"floor": task["floor"], "topdown": topdown, "navmesh_sha256": digest(mesh),
                      "candidate_events": [
                          {**event, "original_xz": world_xz(event["original_xy"], episode["start_position"], angle),
                           "promoted_xz": world_xz(event["promoted_xy"], episode["start_position"], angle)}
                          for event in rows[1]["trace"]["radio_events"]]}
    common = [r for r in all_rows if all(p["navigation"]["success"] for p in all_rows if p["scene"] == r["scene"])]
    result = {"pairs": len(comparisons), "cpu_replayed": len(all_rows), "comparisons": comparisons,
              "whole": {track: summarize([r for r in all_rows if r["track"] == track]) for track in TRACKS},
              "common_success": {track: summarize([r for r in common if r["track"] == track])
                                 for track in TRACKS} if common else None}
    write(batch / "summary.json", result)
    write(batch / "results.json", all_rows)
    write(batch / "maps.json", maps)
    print(json.dumps(result, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "capture", "score"))
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--track", choices=TRACKS)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    args = parser.parse_args()
    batch = args.batch.resolve()
    if ROOT / "runtime" not in batch.parents or not 0 <= args.shard < args.shards:
        parser.error("Expected a project runtime directory and valid shard")
    parent, manifest = identity()
    if args.phase == "prepare":
        batch.mkdir(parents=True)
        write(batch / "manifest.json", manifest)
    elif read(batch / "manifest.json") != manifest:
        raise ValueError("Run identity changed")
    elif args.phase == "capture":
        if not args.track:
            parser.error("--track is required for capture")
        if args.track == "frontier_oracle" and not all(
                (batch / f"{name}.no_signal.json").is_file() for name in manifest["cases"]):
            raise ValueError("Finish all baseline frontier audits before starting the oracle group")
        for name in sorted(manifest["cases"])[args.shard::args.shards]:
            capture(batch, parent, name, args.track)
    else:
        score(batch, parent, sorted(manifest["cases"]))


if __name__ == "__main__":
    main()
