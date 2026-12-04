#!/usr/bin/env python3
"""Score an online wall-loss fit at the frozen VLFM frontier endpoints."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_frontier_prediction import ROOT, SCENES, commit, digest, frozen_inputs, verified_json, write
from objectnav_frontier_rssi import DISTANCE_SCALE_M, NEIGHBORS
from objectnav_vlfm_rssi import SEVERE_DBM
from run_objectnav_vlfm_rssi_prediction import PINS, distance_loss, observed_prefix

DIAGNOSTICS = ROOT / "runtime/diagnostics"
SOURCE_PROTOCOL_SHA = "80e05163657e5cd630cd394fdd9d5355feb1d7264163aed76faecdd819e583fd"
OBSTRUCTION_PROTOCOL_SHA = "ad897cef2224f04ef81d7a9cdcf200c6f01eab54dcdc3eb5356ad8ef6f0b0655"
BASELINE_SHA = "dddd016e0b6c4777433ee7c5c727f1e629e39e142ed208c1580635785e2a0867"
GEOMETRY_SHA = {
    "GsQBY83r3hb": "6b1ed86e1eb83cbf7de22b3cd3d2f0f2db7a4875d5ba48248d50aa603d4f337b",
    "U3oQjwTuMX8": "3e9c73681a6f808fcde4c50f5d06817ed8bf40c484681dbcb0df7209dd8ac5d3",
    "ggNAcMh8JPT": "af44a6ab7b9f66171c5153ea3eb109d27b6505f2d9be91ea9ab362cf030a20a4",
    "qk9eeNeR4vw": "ca1c0beac0dfbcd5e195b996428ccd944ff9c6edf196e4caead7b1daa43f9482",
}
MIN_WEIGHT = 12.
RIDGE = .25
MAX_WALL_DB = 20.
FIXED_WALL_DB = 5.
METHODS = ("history", "estimated_ap", "fixed_wall", "online_wall", "online_wall_supported")


def fit_wall_loss(corrected_rssi, hits, known_fraction):
    """Fit a nonnegative wall loss with a free intercept and shrinkage toward zero."""
    weight = known_fraction ** 2
    if weight.sum() < MIN_WEIGHT:
        return 0.
    hits_centered = hits - np.average(hits, weights=weight)
    variance = np.average(hits_centered ** 2, weights=weight)
    residual = corrected_rssi - np.average(corrected_rssi, weights=weight)
    covariance = np.average(hits_centered * residual, weights=weight)
    return float(np.clip(-covariance / (variance + RIDGE), 0., MAX_WALL_DB)) if variance > 1e-8 else 0.


def forecast(cells, endpoints, ap, observed, geometry):
    """Use only the observations available at the decision step."""
    points = np.array([point for point, _ in cells.values()])
    readings = np.array([rssi for _, rssi in cells.values()])
    distances = np.linalg.norm(endpoints[:, None, :] - points[None, :, :], axis=-1)
    nearest = np.argsort(distances, axis=1, kind="stable")[:, :NEIGHBORS]
    near = np.take_along_axis(distances, nearest, axis=1)
    weight = np.exp(-(near - near[:, :1]) / DISTANCE_SCALE_M)
    weight /= weight.sum(axis=1, keepdims=True)
    history = np.sum(weight * readings[nearest], axis=1)
    if ap is None:
        return dict.fromkeys(METHODS, history), 0., None

    hits, unknown_length = observed.trace(np.asarray([ap]), points)
    ray_length = np.linalg.norm(points - ap, axis=1)
    past_unknown = np.divide(unknown_length[0], ray_length,
                             out=np.zeros_like(ray_length), where=ray_length > 0)
    past_known = 1. - np.clip(past_unknown, 0., 1.)
    target_unknown = np.array([e["end_unknown_fraction"] for e in geometry])
    # Reuse the original ray sampling and relative obstruction for the fixed and fitted arms.
    fixed_correction = np.array([e["end_adjustment_db"] for e in geometry])
    past_corrected = readings + distance_loss(ap, points)
    distance = np.sum(weight * past_corrected[nearest], axis=1) - distance_loss(ap, endpoints)
    wall_db = fit_wall_loss(past_corrected, hits[0], past_known)
    correction = wall_db / FIXED_WALL_DB * fixed_correction
    support = (1. - target_unknown) * np.sum(weight * past_known[nearest], axis=1)
    predictions = (history, distance, distance + fixed_correction,
                   distance + correction, distance + support * correction)
    return dict(zip(METHODS, predictions)), wall_db, target_unknown


def replay_task(task, prepared, trace, receipt, map_path):
    decisions = task["decisions"]
    if not decisions:
        assert receipt["maps"] == 0 and not prepared["decisions"]
        return []
    assert digest(map_path) == receipt["sha256"]
    positions = np.asarray(trace["trace"]["positions"])
    assert len(decisions) == receipt["maps"]
    samples = prepared["samples_dbm"]
    cells, rows, cursor = {}, [], 0
    with gzip.open(map_path, "rt") as maps:
        for decision in decisions:
            step, snapshot = json.loads(next(maps))
            assert step == decision["step"]
            ap = decision["ap"]
            assert ap["source_step"] is None or ap["source_step"] <= step
            cursor = observed_prefix(positions, samples, cursor, step, cells)
            assert len(cells) == decision["observed_cells"]
            candidates = decision["candidates"]
            predictions, wall_db, unknown = forecast(
                cells, np.array([row["endpoint_xz"] for row in candidates]),
                ap["point_xz"], ObservedMap(snapshot),
                [row["geometry"]["estimated_visible"] for row in candidates],
            )
            for index, candidate in enumerate(candidates):
                values = {name: float(value[index]) for name, value in predictions.items()}
                for method, archived in zip(METHODS, ("history", "estimated_ap", "estimated_visible")):
                    assert math.isclose(values[method], candidate["prediction"][archived]["endpoint_dbm"],
                                        abs_tol=1e-9, rel_tol=0.)
                rows.append({
                    "scene": task["scene"], "case": task["case"], "step": step,
                    "candidate": candidate["ordinal"], "x": candidate["endpoint_xz"][0],
                    "z": candidate["endpoint_xz"][1], "ap_status": ap["status"],
                    "unknown_fraction": None if unknown is None else float(unknown[index]),
                    "fitted_wall_db": wall_db, "truth_dbm": candidate["truth"]["endpoint_dbm"], **values,
                })
        assert not maps.readline()
    return rows


def metrics(rows):
    truth = np.array([row["truth_dbm"] for row in rows])
    weak = truth < SEVERE_DBM
    result = {"candidates": len(rows), "weak": int(weak.sum()), "safe": int((~weak).sum()), "methods": {}}
    for name in METHODS:
        predicted = np.array([row[name] for row in rows])
        error = predicted - truth
        result["methods"][name] = {
            "mae_db": float(np.abs(error).mean()) if rows else None,
            "p90_abs_db": float(np.quantile(np.abs(error), .9)) if rows else None,
            "false_safe": int(np.count_nonzero(weak & (predicted >= SEVERE_DBM))),
            "false_weak": int(np.count_nonzero(~weak & (predicted < SEVERE_DBM))),
            "changed_vs_ap": sum(abs(row[name] - row["estimated_ap"]) > 1e-8 for row in rows),
        }
    return result


def run(output):
    prior = DIAGNOSTICS / "objectnav_frontier_obstruction_20261204"
    captured = prior / "capture01"
    csi = DIAGNOSTICS / "objectnav_csi_frontier20_20261202/attempt01"
    source = verified_json(csi / "protocol.json", SOURCE_PROTOCOL_SHA)
    previous = verified_json(prior / "attempt01/protocol.json", OBSTRUCTION_PROTOCOL_SHA)
    assert previous["parent"] == SOURCE_PROTOCOL_SHA
    assert previous["wall_loss_db"] == FIXED_WALL_DB
    baseline = verified_json(prior / "attempt01/summary.json", BASELINE_SHA)
    receipt = verified_json(captured / "receipt.json", previous["capture_receipt_sha256"])
    receipts = {row["case"]: row for row in receipt["tasks"]}
    assert sorted(receipts) == source["cases"]
    manifest, traces, _ = frozen_inputs()
    output.mkdir()
    write(output / "protocol.json", {
        "execution_commit": commit(), "script_sha256": digest(Path(__file__)),
        "source_protocol_sha256": SOURCE_PROTOCOL_SHA, "obstruction_protocol_sha256": OBSTRUCTION_PROTOCOL_SHA,
        "trace_manifest_sha256": PINS["manifest.json"], "trace_results_sha256": PINS["results.json"],
        "profile_sha256": source["profile_sha256"], "vlfm_revision": source["model_revision"],
        "map_receipt_sha256": previous["capture_receipt_sha256"], "case_ids": source["cases"],
        "geometry_sha256": GEOMETRY_SHA,
        "methods": METHODS, "threshold_dbm": SEVERE_DBM, "minimum_weight": MIN_WEIGHT,
        "ridge": RIDGE, "max_wall_loss_db": MAX_WALL_DB, "fixed_wall_loss_db": FIXED_WALL_DB,
        "gate": "At full coverage, lower endpoint MAE and false-safe count without more false-weak predictions than estimated AP.",
    })
    all_rows, all_cases = [], []
    for scene in sorted(SCENES):
        prepared_dir = DIAGNOSTICS / "objectnav_frontier_rssi_compare_20261201"
        prepared_data = verified_json(prepared_dir / f"{scene}.inputs.json", source["prepared_sha256"][scene])
        prepared = {task["case"]: task for task in prepared_data["tasks"]}
        archived = verified_json(csi / f"{scene}.json", previous["source_scene_sha256"][scene])
        geometry = verified_json(prior / f"attempt01/{scene}.json", GEOMETRY_SHA[scene])
        assert [t["case"] for t in archived["cases"]] == [t["case"] for t in geometry["cases"]]
        for task in geometry["cases"]:
            case = task["case"]
            assert case in manifest["cases"] and case.split(".")[0] == scene
            all_rows.extend(replay_task(task, prepared[case], traces[case], receipts[case],
                                        captured / f"{case}.map.jsonl.gz"))
            all_cases.append(case)
    assert sorted(all_cases) == source["cases"]
    summary = {"all": metrics(all_rows), "through_25": metrics([r for r in all_rows if r["step"] <= 25]),
               "per_scene": {s: metrics([r for r in all_rows if r["scene"] == s]) for s in sorted(SCENES)},
               "per_case": {c: metrics([r for r in all_rows if r["case"] == c]) for c in all_cases},
               "by_ap_status": {a: metrics([r for r in all_rows if r["ap_status"] == a])
                                for a in ("confirmed", "provisional", "unavailable")},
               "by_unknown": {group: metrics([r for r in all_rows if r["unknown_fraction"] is not None
                                               and (r["unknown_fraction"] >= .5) == high])
                              for group, high in (("at_least_half", True), ("less_than_half", False))}}
    for group in ("all", "through_25"):
        assert summary[group]["candidates"] == baseline[group]["candidates"]
        for method, archived in zip(METHODS, ("history", "estimated_ap", "estimated_visible")):
            assert math.isclose(summary[group]["methods"][method]["mae_db"],
                                baseline[group]["methods"][archived]["endpoint_mae_db"], abs_tol=1e-9)
            assert summary[group]["methods"][method]["false_safe"] == baseline[group]["methods"][archived]["weak_as_safe"]
            assert summary[group]["methods"][method]["false_weak"] == baseline[group]["methods"][archived]["safe_as_weak"]
    write(output / "summary.json", summary)
    with (output / "frontiers.csv").open("x", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    print(json.dumps({group: summary[group] for group in ("all", "through_25")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
