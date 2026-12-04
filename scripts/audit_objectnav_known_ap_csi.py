#!/usr/bin/env python3
"""Score known-AP predictions on immutable ObjectNav candidate and packet archives."""
import argparse
import base64
import gzip
import json
from pathlib import Path

import numpy as np

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_ap_receiver import WAVELENGTH, frozen_geometry, make_scene, simulate
from audit_objectnav_ap_reproduction import PINS
from audit_objectnav_frontier_prediction import ROOT, SOURCE, commit, digest, verified_json, write
from audit_objectnav_receiver_v2 import COHORTS
from audit_objectnav_wireless_reception import MAX_INTERACTIONS

ARCHIVE = ROOT / "runtime/diagnostics"
RECEIVER = ARCHIVE / "objectnav_receiver_v2_20261201/attempt02/regression"
OBSTRUCTION = ARCHIVE / "objectnav_frontier_obstruction_20261204"
PREPARED = ARCHIVE / "objectnav_frontier_rssi_compare_20261201"
SIDES = np.array([[-1, -1], [-1, 1], [1, -1], [1, 1]])
EXPECTED_TASKS = 20
EXPECTED_CANDIDATES = 4719


def read(path):
    return json.loads(path.read_bytes())


def scene_inputs(scene):
    manifest = verified_json(*COHORTS["regression"])
    observations_path = RECEIVER / scene / "observations.json"
    observations = read(observations_path)
    if observations["manifest_sha256"] != COHORTS["regression"][1]:
        raise ValueError("Unexpected packet manifest")
    task_path = OBSTRUCTION / f"attempt01/{scene}.json"
    prepared_path = PREPARED / f"{scene}.inputs.json"
    maps_receipt_path = OBSTRUCTION / "capture01/receipt.json"
    observations = {x["case"]: x for x in observations["cases"] if x["channel"] == "consolidated"}
    prepared = {x["case"]: x for x in read(prepared_path)["tasks"]}
    receipts = {x["case"]: x for x in read(maps_receipt_path)["tasks"]}
    tasks = read(task_path)["cases"]
    source = {x["case"]: x for x in manifest["cases"] if x["scene"] == scene}
    if {x["case"] for x in tasks} != set(source) or set(observations) != set(source):
        raise ValueError("Packet and candidate cohorts differ")
    result = []
    for task in tasks:
        case = task["case"]
        decisions = []
        for original, xyz in zip(task["decisions"], prepared[case]["decisions"], strict=True):
            if original["step"] != xyz["step"] or not original["candidates"]:
                raise ValueError("Candidate steps differ")
            candidates = []
            for row, match in zip(original["candidates"], xyz["candidates"], strict=True):
                point = match["endpoint_xyz"]
                if not np.allclose(point[::2], row["endpoint_xz"], atol=1e-6, rtol=0):
                    raise ValueError("Candidate positions differ")
                if match["truth_dbm"] != row["truth"]["endpoint_dbm"]:
                    raise ValueError("Frozen multiwall labels differ")
                candidates.append((tuple(point), match["truth_dbm"]))
            decisions.append((original["step"], candidates))
        result.append((source[case], observations[case], receipts[case], decisions))
    pins = {str(x.relative_to(ROOT)): digest(x) for x in
            (observations_path, task_path, prepared_path, maps_receipt_path)}
    return result, pins


def label(scene, output):
    import drjit as dr
    import mitsuba as mi

    dr.set_thread_count(2)
    cases, pins = scene_inputs(scene)
    folder = output / scene
    folder.mkdir()
    geometries = {spec["case"]: frozen_geometry(spec["case"], spec) for spec, *_ in cases}
    world, structure = make_scene(next(iter(geometries.values())), folder)
    results = {}
    for floor in sorted({spec["floor"] for spec, *_ in cases}):
        selected = [(spec, points) for spec, _, _, points in cases if spec["floor"] == floor]
        spec = selected[0][0]
        geo = geometries[spec["case"]]
        floor_spec = geo["floors"][floor]
        ap, = floor_spec["candidates"]
        for other, _ in selected:
            other_spec = geometries[other["case"]]["floors"][floor]
            if other_spec["candidates"] != floor_spec["candidates"]:
                raise ValueError("Expected shared AP for a floor")
        points = sorted({xyz for _, decisions in selected for _, rows in decisions for xyz, _ in rows})
        labels = []
        for start in range(0, len(points), 96):
            xyz = np.array(points[start:start + 96])
            offsets = np.broadcast_to(SIDES * WAVELENGTH / 4, (len(xyz), 4, 2))
            _, _, evidence = simulate(world, structure, geo, spec, xyz, offsets,
                                      max_interactions=MAX_INTERACTIONS, deterministic=True,
                                      consolidate_rays=True)
            labels.extend({"xyz": list(point), **item}
                          for point, item in zip(xyz, evidence, strict=True))
        results[floor] = {"ap_xyz": ap["xyz"], "labels": labels,
                          "height_m": geo["config"]["ap_height_above_floor_m"]
                          - geo["config"]["rx_height_above_floor_m"]}
        print(scene, floor, len(points), sum(x["clean_dbm"] is None for x in labels), flush=True)
    write(folder / "labels.json", {"source_commit": commit(), "manifest_sha256": COHORTS["regression"][1],
                                   "backend": mi.variant(), "input_hashes": pins, "fixed_yaw_deg": 0,
                                   "floors": results})


def score(scene, label_folder, output):
    from objectnav_known_ap_csi import METHODS, PacketHistory, metrics, predict

    cases, pins = scene_inputs(scene)
    labels_file = label_folder / scene / "labels.json"
    labels = read(labels_file)
    if labels["input_hashes"] != pins:
        raise ValueError("Inputs changed since label generation")
    traces = {row["case"]: row["trace"]["positions"] for row in
              verified_json(SOURCE / "results.json", PINS["results.json"]) if row["track"] == "no_signal"}
    results = []
    for spec, observation, receipt, decisions in cases:
        case = spec["case"]
        floor = labels["floors"][spec["floor"]]
        by_xyz = {tuple(row["xyz"]): row for row in floor["labels"]}
        if len(decisions) != receipt["maps"]:
            raise ValueError("Expected one map per decision")
        rows = []
        if decisions:
            path = OBSTRUCTION / f"capture01/{case}.map.jsonl.gz"
            if digest(path) != receipt["sha256"]:
                raise ValueError("Map fingerprint changed")
            channel = np.frombuffer(base64.b64decode(observation["csi_base64"], validate=True),
                                    dtype="<c8").reshape(-1, 4, 64)
            history = PacketHistory(observation["samples"], channel)
            walked = np.asarray(traces[case])[:, ::2]
            with gzip.open(path, "rt") as maps:
                for step, candidates in decisions:
                    map_step, snapshot = json.loads(next(maps))
                    if map_step != step:
                        raise ValueError("Map step changed")
                    xyz = np.asarray([point for point, _ in candidates])
                    result = predict(history, step, np.asarray(floor["ap_xyz"])[::2], floor["height_m"],
                                     xyz[:, ::2], ObservedMap(snapshot))
                    previous_visit = np.linalg.norm(xyz[:, None, ::2] - walked[None, :step + 1, :],
                                                    axis=-1).min(axis=1)
                    for index, (point, multiwall_dbm) in enumerate(candidates):
                        item = by_xyz[point]
                        rows.append({
                            "step": step, "ordinal": index + 1, "xyz": point,
                            "truth_csi_dbm": item["clean_dbm"], "truth_multiwall_dbm": multiwall_dbm,
                            "paths": item["paths"], "blocked": item["blocked"],
                            "previous_visit_distance_m": float(previous_visit[index]),
                            "packets": result["packets"], "virtual_sources": result["virtual_sources"],
                            "field_fitted": result["field_fitted"],
                            "predictions": {key: float(result[key][index]) for key in METHODS},
                        })
        results.append({"case": case, "floor": spec["floor"], "rows": rows})
        print(case, len(rows), flush=True)
    write(output / f"{scene}.json", {"commit": commit(), "input_hashes": pins,
                                    "label_sha256": digest(labels_file), "cases": results,
                                    "metrics": metrics([r for t in results for r in t["rows"]])})


def summary(label_folder, output):
    from objectnav_known_ap_csi import metrics

    manifest = verified_json(*COHORTS["regression"])
    scenes = sorted({row["scene"] for row in manifest["cases"]})
    results = {scene: read(output / f"{scene}.json") for scene in scenes}
    if any(x["commit"] != commit() for x in results.values()):
        raise ValueError("Mixed scoring versions")
    tasks = [t for result in results.values() for t in result["cases"]]
    rows = [row for t in tasks for row in t["rows"]]
    if len(tasks) != EXPECTED_TASKS or len(rows) != EXPECTED_CANDIDATES:
        raise ValueError(f"Unexpected cohort: {len(tasks)} tasks, {len(rows)} candidates")
    unique = [row for t in tasks for row in
              dict(reversed([(tuple(r["xyz"]), r) for r in t["rows"]])).values()]
    write(output / "summary.json", {
        "commit": commit(), "manifest_sha256": COHORTS["regression"][1],
        "labels_by_scene": {s: digest(label_folder / s / "labels.json") for s in scenes},
        "tasks": len(tasks), "tasks_with_candidates": sum(bool(t["rows"]) for t in tasks),
        "all": metrics(rows), "earliest_per_position_per_task": metrics(unique),
        "steps_0_25": metrics([r for r in rows if r["step"] <= 25]),
        "per_scene": {s: r["metrics"] for s, r in results.items()},
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["label", "score", "summary"])
    parser.add_argument("labels", type=Path)
    parser.add_argument("--scene")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.stage == "label":
        label(args.scene, args.labels)
    elif args.stage == "score":
        score(args.scene, args.labels, args.output)
    else:
        summary(args.labels, args.output)


if __name__ == "__main__":
    main()
