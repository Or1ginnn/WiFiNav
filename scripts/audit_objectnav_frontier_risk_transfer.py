#!/usr/bin/env python3
"""Transfer the fixed weak-risk cutoff to disjoint archived train scenes."""
import argparse
from bisect import bisect_right
import csv
import json
from pathlib import Path

import habitat_sim
import numpy as np

from audit_objectnav_ap_random20 import METADATA_SHA, SOURCE, TRACE_SHA, source_traces
from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_frontier_risk_accuracy import DIAG, THRESHOLD_DBM, calibrate, metrics, read_rows
from audit_objectnav_receiver_v2 import COHORTS
from objectnav_floor_protocol import SingleFloor, load_scene
from objectnav_frontier_rssi import DISTANCE_SCALE_M, NEIGHBORS
from objectnav_receiver_v2 import APTrack, select_ap_position
from objectnav_rssi_sensor import PointRSSI
from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE
from run_objectnav_sim_compare import scene_inputs
from run_objectnav_vlfm_rssi_pilot import radio_env
from run_objectnav_vlfm_rssi_prediction import distance_loss, episode_frame, observed_prefix, path_options

ORACLE = "objectnav_vlfm_frontier_oracle_20261130"
ADDITIONAL = "objectnav_vlfm_final_frontier_additional_20261130"
ARCHIVES = {
    ORACLE: ("4d2c8bea9f979c556739eeb4811b0949e49691cb10430a1c070195722b60aba0",
             "3f216d3c1ea10bba9e24fef9ec5a1613ac4e9ba2caf3168e714186255c89ce2c"),
    ADDITIONAL: ("80da9cefbf8099b6a2ac64b10f6e39a317ac6c9b926d7cf372512324bb79653b",
                 "9174078df14ce5dd0efc35cee9b0ee560d5a75ae2d263df5374bab668f9add70"),
}
# Fixed intersection with complete action, pose, CSI, and candidate archives.
CASES = {"4vwGX7U38Ux.30904": ORACLE, "QVAA6zecMHu.198": ORACLE,
         "kJxT5qssH4H.9805": ORACLE, "ceJTwFNjqCt.2666": ADDITIONAL}
CSI_ROOT = DIAG / "objectnav_csi_tracking_20261202"
CAUSAL_SHA = "62e4da337e55de772a534b87a05dcbccbd299572ef64176534ded55ea3f1d361"
OBSERVATIONS = DIAG / "objectnav_receiver_v2_20261201/attempt02/development"


def ap_prefix(case):
    tracker = APTrack()
    steps, locations = [], []
    for entry in case["timeline"]:
        step = entry["step"]
        details = entry["details"]
        state = tracker.update(step, entry["released_xz"], details)
        estimate = select_ap_position(state, details)
        steps.append(step)
        locations.append(estimate["point_xz"])
    return steps, locations


def distance_forecast(cells, query, ap):
    xy = np.array([p for p, _ in cells.values()])
    measured = np.array([r for _, r in cells.values()])
    d = np.linalg.norm(query[:, None, :] - xy[None, :, :], axis=2)
    indexes = np.argsort(d, axis=1, kind="stable")[:, :NEIGHBORS]
    near = np.take_along_axis(d, indexes, axis=1)
    weights = np.exp(-(near - near[:, :1]) / DISTANCE_SCALE_M)
    weights /= weights.sum(axis=1, keepdims=True)
    if ap is None:
        return np.sum(weights * measured[indexes], axis=1)
    return np.sum(weights * (measured + distance_loss(ap, xy))[indexes], axis=1) - distance_loss(ap, query)


def replay(case, source, candidate_trace, geometry_path, geometry, entry, episode, profile, cutoff):
    trace = candidate_trace["trace"]
    assert trace["positions"] == source["trace"]["positions"] and trace["actions"] == source["trace"]["actions"]
    last = source["navigation"]["scored_actions"]
    assert last == entry["last"] == candidate_trace["navigation"]["scored_actions"]
    scene, floor = source["scene"], next(iter(geometry["floors"]))
    observed = verified_json(OBSERVATIONS / scene / "observations.json", entry["observation_sha256"])
    samples, = [r["samples"] for r in observed["cases"] if r["case"] == case and r["channel"] == "consolidated"]
    assert all(s["step"] <= last and s["position_xyz"] == trace["positions"][s["step"]] for s in samples)
    finder = habitat_sim.PathFinder()
    mesh = SOURCE / f"{scene}.navmesh"
    assert digest(mesh) == source["mesh_sha256"] and finder.load_nav_mesh(str(mesh))
    rule = SingleFloor(finder, geometry["floors"][floor]["y"], geometry["config"]["floor_tolerance_m"],
                       profile["stop_radius_m"], profile["max_actions"])
    origin, angle = episode_frame({**episode, "start_position": trace["positions"][0]})
    steps, locations = ap_prefix(entry)
    positions = np.asarray(trace["positions"][:last + 1])
    cells, rows, cursor = {}, [], 0
    with PointRSSI(RADIO_PYTHON, geometry_path, radio_env()) as radio:
        history = radio.sample_many(floor, positions.tolist())
        for d in candidate_trace["frontier_decisions"]:
            step = d["step"]
            if step >= last:
                continue
            options = path_options(rule, positions[step], origin, angle, d)
            if not options:
                continue
            cursor = observed_prefix(positions, history, cursor, step, cells)
            index = bisect_right(steps, step) - 1
            ap = locations[index] if index >= 0 else None
            ends = np.array([path[-1] for _, path in options])
            prediction = distance_forecast(cells, ends[:, [0, 2]], ap)
            truth = radio.sample_many(floor, ends.tolist())
            for i, (point, value, ref) in enumerate(zip(ends, prediction, truth), 1):
                assert ref is not None
                rows.append({"case": case, "scene": scene, "step": step, "candidate": i,
                             "x": float(point[0]), "z": float(point[2]), "ap_available": ap is not None,
                             "estimated_ap": float(value), "truth_dbm": ref,
                             "distance": bool(value < THRESHOLD_DBM), "calibrated_distance": bool(-value >= cutoff)})
    return rows


def summarize(rows):
    if not rows:
        return {"count": 0}
    truth = np.array([r["truth_dbm"] for r in rows])
    values = np.array([r["estimated_ap"] for r in rows])
    return {n: metrics(np.array([r[n] for r in rows]), truth, values) for n in ("distance", "calibrated_distance")}


def run(output):
    train, features = read_rows(DIAG)
    training_scenes = np.array([r["scene"] for r in train])
    weak = np.array([float(r["truth_dbm"]) < THRESHOLD_DBM for r in train])
    cutoff = calibrate(-features[:, 0], weak, training_scenes)
    assert not set(training_scenes) & {case.split(".")[0] for case in CASES}
    manifest_path, manifest_sha = COHORTS["development"]
    manifest = verified_json(manifest_path, manifest_sha)
    cases = {r["case"]: r for r in manifest["cases"]}
    sources = source_traces()
    meta = verified_json(SOURCE / "metadata.json", METADATA_SHA)
    profile = verified_json(VLFM_APEXNAV_PROFILE, meta["execution_profile_sha256"])
    definitions = {s["scene"]: (p, cfg, s) for p, cfg, s, _ in scene_inputs(meta)}
    csi = {case["case"]: case for case in verified_json(CSI_ROOT / "causal_candidates.json", CAUSAL_SHA)["cases"]
           if case["cohort"] == "development"}
    archives = {}
    for name, (manifest_pin, result_pin) in ARCHIVES.items():
        folder = DIAG / name / "results"
        source_meta = verified_json(folder / "manifest.json", manifest_pin)
        assert source_meta["profile_sha256"] == meta["execution_profile_sha256"]
        assert source_meta["policy_revision"] == meta["policy_revision"]
        archives[name] = {f"{r['scene']}.{r['trace']['source_row']}": r
                          for r in verified_json(folder / "results.json", result_pin) if r["track"] == "no_signal"}
    output.mkdir()
    write(output / "protocol.json", {
        "execution_commit": commit(), "script_sha256": digest(Path(__file__)), "threshold_dbm": THRESHOLD_DBM,
        "decision_cutoff_dbm": -cutoff, "test_cases": CASES, "source_archives": ARCHIVES,
        "training_scenes": sorted(set(training_scenes)), "csi_sha256": CAUSAL_SHA,
        "source_manifest_sha256": manifest_sha, "medium_source_results_sha256": TRACE_SHA,
        "profile_sha256": meta["execution_profile_sha256"], "vlfm_revision": meta["policy_revision"],
        "test_observation_sha256": {case: csi[case]["observation_sha256"] for case in CASES},
    })
    rows, per_case = [], {}
    for case, name in CASES.items():
        source = sources[case]
        spec = cases[case]
        geometry_file = manifest_path.parent / f"{case}.geometry.json"
        geometry = verified_json(geometry_file, spec["geometry_sha256"])
        path, conf, scene = definitions[source["scene"]]
        _, episodes, _ = load_scene(path, scene, conf, split="train")
        episode = episodes["episodes"][source["source_row"]]
        current = replay(case, source, archives[name][case], geometry_file, geometry, csi[case], episode, profile, cutoff)
        rows.extend(current)
        per_case[case] = summarize(current)
        print(case, len(current), flush=True)
    assert rows
    unique = {}
    for row in rows:
        unique.setdefault((row["case"], row["x"], row["z"]), row)
    write(output / "summary.json", {"all": summarize(rows), "per_case": per_case,
                                    "first_coordinate": summarize(list(unique.values()))})
    with (output / "frontiers.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
