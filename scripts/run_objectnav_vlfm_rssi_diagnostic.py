#!/usr/bin/env python3
"""Explain the frozen RSSI rule on the two train episodes with detour witnesses."""
import argparse
from collections import Counter
import math
from pathlib import Path

import habitat_sim
import numpy as np
import quaternion

from objectnav_floor_protocol import ROOT
from objectnav_rssi_sensor import PointRSSI
from objectnav_vlfm_baseline import VLFM
from objectnav_vlfm_rssi import CANDIDATES, COVERED_DBM, MAX_VISUAL_GAP, SEVERE_DBM
from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE, execute, simulator, write
from run_objectnav_navmesh_pilot import digest, read, revision
from run_objectnav_vlfm_rssi_pilot import MODEL_KEYS, radio_env, task_rules, verification_inputs


PARENT = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_pilot_20261130_v2/results"
FINGERPRINTS = {
    "manifest.json": "90869df760ccb389207dd817ed66cea0b4690535662f5c1432b92e254dcda878",
    "diagnosis.json": "b8ed355d3b344627055265af48e04c48349c8e8274564b73371e73a4dd73296f",
    "results.json": "c30fe470a2ef6a8af49b9bf107b1b19f589f3b958273f293fb0c99f6d71bc724",
}
CASES = {"ceJTwFNjqCt": 38798, "kJxT5qssH4H": 9805}
MAX_SNAP_M = .25


def visual_ok(lead, other):
    return lead["visual_score"] - other["visual_score"] <= MAX_VISUAL_GAP


def blocking_condition(candidates):
    if len(candidates) < 2:
        return "fewer_than_two_candidates"
    lead, *others = candidates[:CANDIDATES]
    if lead["estimated_dbm"] is None:
        return "leader_history_insufficient"
    if lead["estimated_dbm"] >= SEVERE_DBM:
        return "leader_estimate_above_severe"
    known = [option for option in others if option["estimated_dbm"] is not None]
    if not known:
        return "alternatives_history_insufficient"
    covered = [option for option in known if option["estimated_dbm"] >= COVERED_DBM]
    if not covered:
        return "no_covered_alternative_in_history"
    if not any(visual_ok(lead, option) for option in covered):
        return "visual_gap"
    return "proposed"


def world_xz(xy, start, angle):
    # Habitat episodic XY is (-z, -x) relative to the original start.
    u, v = xy
    return (start[0] - math.cos(angle) * v - math.sin(angle) * u,
            start[2] + math.sin(angle) * v - math.cos(angle) * u)


def offline_endpoints(decision, rule, sensor, floor, episode, position):
    x, y, z, w = episode["start_rotation"]
    angle = float(quaternion.as_rotation_vector(quaternion.quaternion(w, x, y, z))[1])
    start = episode["start_position"]
    if math.dist(world_xz(decision["robot_xy"], start, angle), (position[0], position[2])) > .0001:
        raise ValueError("Recorded radio history and VLFM frontier coordinates disagree")
    for candidate in decision["candidates"]:
        u, v = world_xz(candidate["xy"], start, angle)
        target = rule.finder.snap_point(np.asarray((u, position[1], v), dtype=np.float32))
        candidate["offline_endpoint_dbm"] = None
        if (not all(map(math.isfinite, target)) or math.hypot(target[0] - u, target[2] - v) > MAX_SNAP_M
                or not rule.executed_pose_on_floor(target)):
            continue
        path = rule.shortest(position, [target])
        if path is not None and rule.on_floor(path.points):
            candidate["offline_endpoint_dbm"] = sensor.sample(floor, target)


def summarize_decisions(trace, decisions):
    counts = Counter()
    reasons = Counter()
    for decision in decisions:
        candidates = decision["candidates"]
        reason = blocking_condition(candidates)
        reasons[reason] += 1
        if (reason == "proposed") != (decision["promoted_index"] is not None):
            raise ValueError("Recorded trigger conditions differ from the actual rule")
        if len(candidates) < 2:
            continue
        counts["multiple_candidates"] += 1
        lead, *others = candidates
        population = others[:CANDIDATES - 1]
        if any(visual_ok(lead, a) for a in population):
            counts["near_tied_alternative"] += 1
        if lead["estimated_dbm"] is not None:
            counts["leader_history_available"] += 1
        if any(a["estimated_dbm"] is not None for a in population):
            counts["alternative_history_available"] += 1
        truth = lead["offline_endpoint_dbm"]
        if truth is not None:
            counts["leader_endpoint_audited"] += 1
        if truth is not None and truth < SEVERE_DBM:
            counts["leader_endpoint_severe"] += 1
            alternatives = [a for a in others if a["offline_endpoint_dbm"] is not None
                            and a["offline_endpoint_dbm"] >= COVERED_DBM]
            if alternatives:
                counts["covered_alternative_endpoint_any_rank"] += 1
            if any(a in alternatives and visual_ok(lead, a) for a in population):
                counts["covered_alternative_endpoint_visual_gate"] += 1
    return {"steps": len(trace["actions"]), "exploration_steps": len(decisions),
            "observed_rssi_samples": trace["observed_rssi_samples"],
            "first_blocking_condition": dict(reasons), "checks": dict(counts)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / "runtime" not in output.parents or output.exists():
        parser.error("--output must be a new directory under project runtime")
    if habitat_sim.__version__ != "0.3.0" or any(digest(PARENT / p) != value for p, value in FINGERPRINTS.items()):
        raise ValueError("Frozen development run or Habitat version changed")
    manifest = read(PARENT / "manifest.json")
    profile = read(VLFM_APEXNAV_PROFILE)
    model = VLFM.metadata(profile["camera"])
    if profile != manifest["profile"] or any(model[key] != manifest[key] for key in MODEL_KEYS):
        raise ValueError("Diagnostic must use the same model and execution profile")
    parent = {row["scene"]: row for row in read(PARENT / "results.json") if row["track"] == "observed_rssi"}
    output.mkdir(parents=True)
    write(output / "metadata.json", {"execution_commit": revision(), "parent_hashes": FINGERPRINTS,
                                     "profile_sha256": digest(VLFM_APEXNAV_PROFILE), "cases": CASES, **model})
    summaries = {}
    for name, source_row in CASES.items():
        path, geometry, task, source, episode = verification_inputs(PARENT, manifest, name)
        if task["source_row"] != source_row:
            raise ValueError(f"Changed diagnostic task: {name}")
        with simulator(geometry, render=True, gpu_device=0, rgbd=True, profile=profile) as sim, \
                PointRSSI(RADIO_PYTHON, path, radio_env()) as sensor:
            rule, views = task_rules(sim, geometry, task, source, profile)
            policy = VLFM(camera=profile["camera"], rssi_frontiers=True, rssi_diagnostics=True)
            sim.seed(0)
            try:
                trace = execute(sim, episode, rule, task, policy,
                                mapping=lambda p: sensor.sample(task["floor"], p), trace_target=True)
            finally:
                policy.close()
            score = rule.score(episode["start_position"], views, task["reference_bounds"], trace)
            original = parent[name]
            identical = (score == original["navigation"] and all(
                trace[k] == original["trace"][k] for k in ("actions", "positions", "collisions", "observed_rssi_samples")))
            for decision in policy.radio_decisions:
                if decision["candidates"]:
                    offline_endpoints(decision, rule, sensor, task["floor"], episode,
                                      trace["positions"][decision["step"]])
            summary = {**summarize_decisions(trace, policy.radio_decisions),
                       "reproduces_original": identical, "termination": score["termination"]}
            file = output / f"{name}.json"
            write(file, {"navigation": score, "trace": trace, "decisions": policy.radio_decisions, "summary": summary})
            summaries[name] = {**summary, "trace_sha256": digest(file)}
            print(name, summary, flush=True)
    write(output / "summary.json", summaries)


if __name__ == "__main__":
    main()
