#!/usr/bin/env python3
"""Compare causal RSSI prediction and blind AP fitting on frozen VLFM decisions."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import mean, median

import habitat_sim
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

from objectnav_floor_protocol import ROOT, SingleFloor
from objectnav_rssi_sensor import PointRSSI
from objectnav_vlfm_rssi import (
    CELL_M, MAX_VISUAL_GAP, MIN_CELLS, MIN_ROUTE_SAVING_M, SEVERE_DBM, SUPPORT_RADIUS_M,
    safer_frontier,
)
from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE, write
from run_objectnav_navmesh_pilot import digest, read, revision
from run_objectnav_vlfm_frontier_risk import RISK_STEP_M, episode_frame
from run_objectnav_vlfm_rssi_diagnostic import MAX_SNAP_M, world_xz
from run_objectnav_vlfm_rssi_holdout import case_inputs, development_inputs
from run_objectnav_vlfm_rssi_pilot import radio_env
from solve_objectnav_rssi_graph import navigation_mesh_path, sample_route


SOURCE = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_holdout_20261130/results"
PINS = {"manifest.json": "cd395498bbb47b195f9c74e980e64e1ad150838966e3b3aa04f1fda28202bfa5",
        "results.json": "20668e9f88f643972a786acaf1be7c825c37297449134cb007fa7cb727eadb04"}
METHODS = ("history", "fit_ap", "known_ap_distance")
MIN_AP_CELLS = 12
MIN_LATERAL_STD_M = .30
AP_SEARCH_MARGIN_M = 12.
ROBUST_SCALE_DB = 4.


def distance_loss(ap, xy):
    # Fixed 20 dB per decade and nominal vertical separation of 1 m.
    return 10. * np.log10(np.sum((xy - ap)**2, axis=1) + 1.)


def ap_fit(xy, readings):
    if len(xy) < MIN_AP_CELLS or np.linalg.svd(xy - xy.mean(axis=0), compute_uv=False)[-1] < (
            MIN_LATERAL_STD_M * math.sqrt(len(xy))):
        return None
    strongest = xy[np.argmax(readings)]
    guesses = [xy.mean(axis=0), strongest, *(strongest + v for v in
                                             np.array([[4,0],[-4,0],[0,4],[0,-4]]))]
    lower = [*(xy.min(axis=0) - AP_SEARCH_MARGIN_M), -105.]
    upper = [*(xy.max(axis=0) + AP_SEARCH_MARGIN_M), -25.]

    def residual(params):
        return params[2] - distance_loss(params[:2], xy) - readings

    fits = []
    for origin in guesses:
        intercept = np.clip(np.median(readings + distance_loss(origin, xy)), -105., -25.)
        fit = least_squares(residual, [*origin, intercept], bounds=(lower, upper),
                            loss="soft_l1", f_scale=ROBUST_SCALE_DB, max_nfev=80)
        if fit.success:
            fits.append(fit)
    return min(fits, key=lambda f: f.cost).x if fits else None


def history_values(tree, readings, points):
    if tree is None:
        return np.full(len(points), np.nan)
    groups = tree.query_ball_point(points, SUPPORT_RADIUS_M)
    return np.array([np.median(readings[indices]) if len(indices) >= MIN_CELLS else np.nan
                     for indices in groups])


def route_profile(points, signals):
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    average = (signals[1:] + signals[:-1]) * .5
    severe = float(lengths[average < SEVERE_DBM].sum())
    unknown = float(lengths[~np.isfinite(average)].sum())
    return {"severe_m": severe, "unknown_m": unknown, "length_m": float(lengths.sum()),
            "endpoint_dbm": float(signals[-1]) if np.isfinite(signals[-1]) else None}


def history_choice(profiles):
    eligible = [i for i,p in enumerate(profiles[1:], 1)
                if profiles[0]["severe_m"] - p["severe_m"] - p["unknown_m"] >= MIN_ROUTE_SAVING_M]
    return min(eligible, key=lambda i: (profiles[i]["severe_m"] + profiles[i]["unknown_m"],
                                         profiles[i]["length_m"], i), default=None)


def path_options(rule, state, origin, angle, decision):
    logged = decision["candidates"]
    selected = next((p for p in logged if p["xy"] == decision.get("selected_xy")), None)
    if selected is None:
        return []
    alternatives = [p for p in logged if p is not selected
                    and selected["visual_score"] - p["visual_score"] <= MAX_VISUAL_GAP]
    if not alternatives:
        return []
    options = []
    for index, candidate in enumerate([selected, *alternatives]):
        x, z = world_xz(candidate["xy"], origin, angle)
        snapped = rule.finder.snap_point(np.array([x, state[1], z], dtype=np.float32))
        if np.isfinite(snapped).all() and math.hypot(snapped[0]-x, snapped[2]-z) <= MAX_SNAP_M:
            path = rule.shortest(state, [snapped])
            if path and rule.on_floor(path.points):
                options.append((candidate["xy"], np.asarray(sample_route(path.points, RISK_STEP_M))))
                continue
        if index == 0:
            return []
    return options if len(options) > 1 else []


def observed_prefix(history_xyz, history_rssi, cursor, end, cells):
    """Consume only samples at indices 0..end, the pose at the decision is allowed."""
    for i in range(cursor, end + 1):
        xy = history_xyz[i][[0,2]]
        value = history_rssi[i]
        if value is not None and math.isfinite(value):
            key = tuple(np.floor(xy / CELL_M).astype(int))
            cells.setdefault(key, (xy, value))
    return end + 1


def predict(options, cells, known_ap):
    xy = np.array([p for p,_ in cells.values()]).reshape(-1, 2)
    readings = np.array([v for _,v in cells.values()])
    tree = cKDTree(xy) if len(xy) else None
    result = {"history": [], "fit_ap": None, "known_ap_distance": None}
    fit = ap_fit(xy, readings)
    if fit is not None:
        result["fit_ap"] = []
        result["known_ap_distance"] = []
        known_intercept = float(np.median(readings + distance_loss(known_ap, xy)))
    for _, points in options:
        queries = points[:,[0,2]]
        result["history"].append(route_profile(points, history_values(tree, readings, queries)))
        if fit is not None:
            result["fit_ap"].append(route_profile(points, fit[2] - distance_loss(fit[:2], queries)))
            result["known_ap_distance"].append(
                route_profile(points, known_intercept - distance_loss(known_ap, queries)))
    return result, fit[:2].tolist() if fit is not None else None


def evaluate_case(inputs, baseline, profile):
    path, geometry, task, _, episode = inputs
    finder = habitat_sim.PathFinder()
    if not finder.load_nav_mesh(str(navigation_mesh_path(geometry))):
        raise ValueError("Frozen NavMesh did not load")
    floor = geometry["floors"][task["floor"]]
    rule = SingleFloor(finder, floor["y"], geometry["config"]["floor_tolerance_m"],
                       profile["stop_radius_m"], profile["max_actions"])
    origin, angle = episode_frame(episode)
    trace, nav = baseline["trace"], baseline["navigation"]
    positions = np.asarray(trace["positions"][:nav["scored_actions"] + 1])
    known_ap = np.asarray(floor["candidates"][0]["xyz"])[[0,2]]
    with PointRSSI(RADIO_PYTHON, path, radio_env()) as sensor:
        history_rssi = sensor.sample_many(task["floor"], positions.tolist())
        cells, cursor, fit_cache, records = {}, 0, {}, []
        for decision in baseline["frontier_decisions"]:
            step = decision["step"]
            if step >= nav["scored_actions"]:
                continue
            if step < cursor:
                raise ValueError("Archived decisions are not chronological")
            cursor = observed_prefix(positions, history_rssi, cursor, step, cells)
            options = path_options(rule, positions[step], origin, angle, decision)
            if not options:
                continue
            key = (len(cells), tuple(positions[step]), tuple(tuple(c) for c,_ in options))
            if key not in fit_cache:
                fit_cache[key] = predict(options, cells, known_ap)
            estimates, fitted_ap = fit_cache[key]
            measured = []
            for _, points in options:
                readings = sensor.sample_many(task["floor"], points.tolist())
                truth = route_profile(points, np.asarray(readings, dtype=float))
                if truth["unknown_m"] or truth["endpoint_dbm"] is None:
                    raise ValueError("Simulation label missing")
                measured.append(truth)
            oracle = safer_frontier(measured)
            selected = {method: (None if profiles is None else
                                 history_choice(profiles) if method == "history" else safer_frontier(profiles))
                        for method, profiles in estimates.items()}
            records.append({"step": step, "observed_cells": len(cells), "truth": measured, "oracle_pick": oracle,
                            "prediction": estimates, "choices": selected, "fitted_ap_xz": fitted_ap,
                            "ap_error_m": math.dist(fitted_ap, known_ap) if fitted_ap is not None else None})
    return {"case": baseline["case"], "scene": baseline["scene"], "logged_decisions": len(baseline["frontier_decisions"]),
            "records": records}


def report(cases):
    items = [item for case in cases for item in case["records"]]
    good_decisions = sum(r["oracle_pick"] is not None for r in items)
    errors = [r["ap_error_m"] for r in items if r["ap_error_m"] is not None]
    metrics = {}
    for method in METHODS:
        outcomes = Counter()
        endpoint_errors, same_endpoints, eligible_lengths = [], [], []
        method_key = "choice"
        reports = [r for r in items if r["prediction"][method] is not None]
        for row in reports:
            coordinates = zip(row["prediction"][method], row["truth"], row["prediction"]["history"])
            for predicted, actual, local in coordinates:
                eligible_lengths.append((predicted["length_m"]-predicted["unknown_m"], predicted["length_m"]))
                if predicted["endpoint_dbm"] is not None:
                    error = abs(predicted["endpoint_dbm"]-actual["endpoint_dbm"])
                    endpoint_errors.append(error)
                    if local["endpoint_dbm"] is not None and row["prediction"]["fit_ap"] is not None:
                        same_endpoints.append(error)
            selected = row["choices"][method]
            if selected is None:
                continue
            outcomes[method_key] += 1
            saving = row["truth"][0]["severe_m"]-row["truth"][selected]["severe_m"]
            outcomes["helpful" if saving >= MIN_ROUTE_SAVING_M else "harmful" if saving < -1e-6 else "below_margin"] += 1
        metrics[method] = {"reported_decisions": len(reports), "by_pick": dict(outcomes),
                           "endpoint_predictions": len(endpoint_errors),
                           "endpoint_mae_db": mean(endpoint_errors) if endpoint_errors else None,
                           "shared_endpoint_predictions": len(same_endpoints),
                           "shared_endpoint_mae_db": mean(same_endpoints) if same_endpoints else None,
                           "conditional_supported_route_fraction": (
                               sum(k for k,_ in eligible_lengths)/sum(t for _,t in eligible_lengths)
                               if eligible_lengths else None)}
    return {"cases": len(cases), "logged_baseline_decisions": sum(c["logged_decisions"] for c in cases),
            "matched_decisions": len(items), "oracle_helpful_decisions": good_decisions,
            "candidate_endpoints": sum(len(r["truth"]) for r in items),
            "blind_ap_fit_decisions": len(errors), "blind_ap_median_error_m": median(errors) if errors else None,
            "blind_ap_final_fit_errors_m": [next((r["ap_error_m"] for r in reversed(c["records"])
                                                  if r["ap_error_m"] is not None), None) for c in cases],
            "methods": metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("scene", "summarize"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scene")
    args = parser.parse_args()
    out = args.out.resolve()
    if ROOT / "runtime" not in out.parents or habitat_sim.__version__ != "0.3.0":
        parser.error("Use Habitat 0.3.0 and an output under project runtime")
    if any(digest(SOURCE / name) != checksum for name,checksum in PINS.items()):
        raise ValueError("Frozen 24-pair source changed")
    manifest = read(SOURCE / "manifest.json")
    _, _, scenes = development_inputs()
    baselines = {r["case"]: r for r in read(SOURCE / "results.json") if r["track"] == "no_signal"}
    if baselines.keys() != manifest["cases"].keys():
        raise ValueError("Frozen NoSignal task identities differ")
    if args.phase == "scene":
        if args.scene not in scenes:
            parser.error("Select one of the frozen train scenes")
        profile = read(VLFM_APEXNAV_PROFILE)
        result = []
        for tag, case in manifest["cases"].items():
            if case["scene"] == args.scene:
                inputs = case_inputs(SOURCE, tag, case, scenes)
                result.append(evaluate_case(inputs, baselines[tag], profile))
                print(tag, len(result[-1]["records"]), flush=True)
        write(out / f"{args.scene}.json", result)
    else:
        cases = [c for scene in sorted(scenes) for c in read(out / f"{scene}.json")]
        if len(cases) != len(baselines) or {c["case"] for c in cases} != baselines.keys():
            raise ValueError("Prediction audit is missing tasks")
        summary = {"execution_commit": revision(), "source_pins": PINS,
                   "profile_sha256": manifest["profile_sha256"], "model_revision": manifest["policy_revision"],
                   "route_step_m": RISK_STEP_M, "severe_dbm": SEVERE_DBM, "min_saving_m": MIN_ROUTE_SAVING_M,
                   "min_ap_cells": MIN_AP_CELLS, "min_lateral_std_m": MIN_LATERAL_STD_M,
                   "ap_margin_m": AP_SEARCH_MARGIN_M, "robust_scale_db": ROBUST_SCALE_DB,
                   **report(cases)}
        write(out / "summary.json", summary)
        print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
