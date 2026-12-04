#!/usr/bin/env python3
"""Run a 2-D PropEM-style linear RSSI adaptation and audit frontier coordinates."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path

import habitat_sim
import numpy as np

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_frontier_prediction import ROOT, SCENES, SOURCE, commit, digest, frozen_inputs, verified_json, write
from audit_objectnav_frontier_wall_fit import GEOMETRY_SHA, OBSTRUCTION_PROTOCOL_SHA, SOURCE_PROTOCOL_SHA
from objectnav_frontier_rssi import DISTANCE_SCALE_M, NEIGHBORS
from objectnav_vlfm_rssi import MAX_VISUAL_GAP, SEVERE_DBM
from run_objectnav_vlfm_rssi_holdout import case_inputs, development_inputs
from run_objectnav_vlfm_rssi_prediction import (
    MAX_SNAP_M, PINS, SingleFloor, distance_loss, episode_frame, navigation_mesh_path,
    observed_prefix, path_options, world_xz,
)

DIAG = ROOT / "runtime/diagnostics"
MIN_CELLS = 12
RIDGE = .25
ARMS = {"refit_distance": 1, "visibility": 3, "visibility_shadow_unknown": 5}
METHODS = ("history", "estimated_ap", "online_wall", *ARMS)
WALL_RESULTS_SHA = "9a133432e6be7109cfb5de389e9879116544743aa5dd1a4aed4c47ea8ddaaf89"


def ridge_correction(features, residual):
    centered = features - features.mean(axis=0)
    gram = centered.T @ centered / len(centered)
    return np.linalg.solve(gram + RIDGE * np.eye(gram.shape[0]), centered.T @ residual / len(centered))


def forecasts(cells, targets, ap, observed):
    points = np.array([p for p, _ in cells.values()])
    rssi = np.array([r for _, r in cells.values()])
    distances = np.linalg.norm(targets[:, None, :] - points[None, :, :], axis=-1)
    indexes = np.argsort(distances, axis=1, kind="stable")[:, :NEIGHBORS]
    neighbor_distances = np.take_along_axis(distances, indexes, axis=1)
    weights = np.exp(-(neighbor_distances - neighbor_distances[:, :1]) / DISTANCE_SCALE_M)
    weights /= weights.sum(axis=1, keepdims=True)
    history = np.sum(weights * rssi[indexes], axis=1)
    if ap is None:
        return {"history": history, "estimated_ap": history, **dict.fromkeys(ARMS, history)}, False
    past_distance = distance_loss(ap, points)
    next_distance = distance_loss(ap, targets)
    base = np.sum(weights * (rssi + past_distance)[indexes], axis=1) - next_distance
    results = {"history": history, "estimated_ap": base, **dict.fromkeys(ARMS, base)}
    if len(points) < MIN_CELLS:
        return results, False

    # PropEM visibility split, plus occupied and unknown ray lengths kept separate.
    combined = np.concatenate((points, targets))
    crossings, unknown, occupied = observed.trace(np.asarray([ap]), combined, occupied_length=True)
    blocked = crossings[0] > 0
    log_range = np.concatenate((past_distance, next_distance)) / 10.
    features = np.column_stack((log_range, blocked, blocked * log_range, occupied[0], unknown[0] / 5.))
    known = features[:len(points)]
    difference = features[len(points):] - np.sum(weights[:, :, None] * known[indexes], axis=1)
    residual = rssi + past_distance
    for name, columns in ARMS.items():
        coef = ridge_correction(known[:, :columns], residual)
        results[name] = base + difference[:, :columns] @ coef
    return results, True


def coordinate_audit(candidates, decision, position, rule, origin, heading):
    source = next(p for p in decision["candidates"] if p["xy"] == decision["selected_xy"])
    comparable = [p for p in decision["candidates"]
                  if source["visual_score"] - p["visual_score"] <= MAX_VISUAL_GAP]
    options = path_options(rule, position, origin, heading, decision)
    assert len(options) == len(candidates)
    geometry = []
    for (xy, path), expected in zip(options, candidates):
        x, z = world_xz(xy, origin, heading)
        end = path[-1]
        assert [x, z] == expected["frontier_xz"] and end.tolist() == expected["endpoint_xyz"]
        raw = np.array([x, end[1], z], dtype=np.float32)
        offset = math.hypot(x - end[0], z - end[2])
        assert math.isclose(offset, expected["snap_distance_m"], abs_tol=1e-9) and offset <= MAX_SNAP_M
        assert rule.finder.is_navigable(end) and rule.in_band(end)
        geometry.append((x, z, offset, bool(rule.finder.is_navigable(raw))))
    return geometry, len(comparable) - len(options)


def replay(task, prepared, trace, receipt, map_path, rule, episode, reference):
    decisions = task["decisions"]
    assert [d["step"] for d in decisions] == [d["step"] for d in prepared["decisions"]]
    if not decisions:
        assert receipt["maps"] == 0
        return [], 0
    assert len(decisions) == receipt["maps"] and digest(map_path) == receipt["sha256"]
    origin, angle = episode_frame(episode)
    logged = {d["step"]: d for d in trace["frontier_decisions"]}
    positions = np.asarray(trace["trace"]["positions"])
    cells, rows, cursor, rejected = {}, [], 0, 0
    with gzip.open(map_path, "rt") as maps:
        for decision, frozen in zip(decisions, prepared["decisions"]):
            step, snapshot = json.loads(next(maps))
            assert step == decision["step"]
            ap = decision["ap"]
            assert ap["source_step"] is None or ap["source_step"] <= step
            cursor = observed_prefix(positions, prepared["samples_dbm"], cursor, step, cells)
            assert len(cells) == decision["observed_cells"]
            geometry, removed = coordinate_audit(frozen["candidates"], logged[step], positions[step], rule, origin, angle)
            rejected += removed
            candidates = decision["candidates"]
            assert len(candidates) == len(geometry)
            out, active = forecasts(cells, np.array([r["endpoint_xz"] for r in candidates]),
                                    ap["point_xz"], ObservedMap(snapshot))
            for index, (candidate, report) in enumerate(zip(candidates, geometry)):
                ordinal = candidate["ordinal"]
                archived = reference.pop((task["case"], step, ordinal))
                truth = candidate["truth"]["endpoint_dbm"]
                endpoint = candidate["endpoint_xz"]
                assert truth == float(archived["truth_dbm"])
                assert endpoint == [float(archived["x"]), float(archived["z"])]
                forecast = {name: float(values[index]) for name, values in out.items()}
                assert all(math.isclose(forecast[n], float(archived[n]), abs_tol=1e-9, rel_tol=0.)
                           for n in ("history", "estimated_ap"))
                x, z, snap, navigable = report
                rows.append({"case": task["case"], "scene": task["scene"], "step": step, "candidate": ordinal,
                             "raw_x": x, "raw_z": z, "endpoint_x": endpoint[0], "endpoint_z": endpoint[1],
                             "raw_navigable": navigable, "snap_m": snap, "ap_status": ap["status"],
                             "fit_available": active, "truth_dbm": truth,
                             "online_wall": float(archived["online_wall"]), **forecast})
        assert not maps.readline()
    return rows, rejected


def summarize(rows):
    positions = np.array([r["snap_m"] for r in rows])
    truth = np.array([r["truth_dbm"] for r in rows])
    weak = truth < SEVERE_DBM
    result = {"count": len(rows), "actual_weak": int(weak.sum()),
              "fitted_count": sum(r["fit_available"] for r in rows),
              "raw_navigable": sum(r["raw_navigable"] for r in rows),
              "snap_within_5cm": int(np.count_nonzero(positions <= .05)),
              "snap_median_m": float(np.median(positions)) if rows else None,
              "snap_p95_m": float(np.quantile(positions, .95)) if rows else None,
              "snap_max_m": float(positions.max()) if rows else None, "methods": {}}
    for method in METHODS:
        prediction = np.array([r[method] for r in rows])
        errors = np.abs(prediction - truth)
        result["methods"][method] = {"mae_db": float(errors.mean()) if rows else None,
                                    "p90_db": float(np.quantile(errors, .9)) if rows else None,
                                    "false_safe": int(np.count_nonzero(weak & (prediction >= SEVERE_DBM))),
                                    "false_weak": int(np.count_nonzero(~weak & (prediction < SEVERE_DBM)))}
    return result


def run(output):
    prior = DIAG / "objectnav_frontier_obstruction_20261204"
    capture = prior / "capture01"
    parent = verified_json(prior / "attempt01/protocol.json", OBSTRUCTION_PROTOCOL_SHA)
    csi = DIAG / "objectnav_csi_frontier20_20261202/attempt01"
    source = verified_json(csi / "protocol.json", SOURCE_PROTOCOL_SHA)
    assert parent["parent"] == SOURCE_PROTOCOL_SHA
    receipt = verified_json(capture / "receipt.json", parent["capture_receipt_sha256"])
    receipts = {r["case"]: r for r in receipt["tasks"]}
    assert sorted(receipts) == source["cases"]
    reference_file = DIAG / "objectnav_frontier_wall_fit_20261204/attempt01/frontiers.csv"
    assert digest(reference_file) == WALL_RESULTS_SHA
    with reference_file.open(encoding="utf-8-sig") as file:
        reference = {(r["case"], int(r["step"]), int(r["candidate"])): r for r in csv.DictReader(file)}
    assert len(reference) == 4719
    manifest, traces, profile = frozen_inputs()
    _, _, scenes = development_inputs()
    output.mkdir()
    write(output / "protocol.json", {
        "execution_commit": commit(), "script_sha256": digest(Path(__file__)),
        "source_manifest_sha256": PINS["manifest.json"], "source_results_sha256": PINS["results.json"],
        "profile_sha256": source["profile_sha256"], "vlfm_revision": source["model_revision"],
        "obstruction_protocol_sha256": OBSTRUCTION_PROTOCOL_SHA, "csi_protocol_sha256": SOURCE_PROTOCOL_SHA,
        "wall_results_sha256": WALL_RESULTS_SHA, "cases": source["cases"],
        "ridge": RIDGE, "minimum_cells": MIN_CELLS, "max_snap_m": MAX_SNAP_M, "severe_dbm": SEVERE_DBM,
        "criterion": "Lower false-safe count and MAE without extra false-weak calls vs estimated AP.",
    })
    all_rows, rejected, cases = [], 0, []
    for scene in sorted(SCENES):
        prepared_path = DIAG / "objectnav_frontier_rssi_compare_20261201" / f"{scene}.inputs.json"
        prepared = {r["case"]: r for r in verified_json(prepared_path, source["prepared_sha256"][scene])["tasks"]}
        previous = verified_json(prior / f"attempt01/{scene}.json", GEOMETRY_SHA[scene])
        for task in previous["cases"]:
            case = task["case"]
            _, geometry, task_config, _, episode = case_inputs(SOURCE, case, manifest["cases"][case], scenes)
            finder = habitat_sim.PathFinder()
            assert finder.load_nav_mesh(str(navigation_mesh_path(geometry)))
            rule = SingleFloor(finder, geometry["floors"][task_config["floor"]]["y"],
                               geometry["config"]["floor_tolerance_m"], profile["stop_radius_m"],
                               profile["max_actions"])
            rows, removed = replay(task, prepared[case], traces[case], receipts[case],
                                   capture / f"{case}.map.jsonl.gz", rule, episode, reference)
            all_rows.extend(rows)
            cases.append(case)
            rejected += removed
    assert sorted(cases) == source["cases"] and not reference
    groups = {"all": all_rows, "through_25": [r for r in all_rows if r["step"] <= 25],
              "fitted": [r for r in all_rows if r["fit_available"]],
              **{s: [r for r in all_rows if r["scene"] == s] for s in sorted(SCENES)}}
    results = {name: summarize(rows) for name, rows in groups.items()}
    assert results["all"]["methods"]["estimated_ap"]["false_safe"] == 782
    write(output / "summary.json", {"groups": results, "filtered_alternatives_at_matched_steps": rejected})
    with (output / "frontiers.csv").open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    print(json.dumps({key: results[key] for key in ("all", "through_25")}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
