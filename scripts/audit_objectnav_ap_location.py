#!/usr/bin/env python3
"""Measure published FLog AP localization accuracy on fixed RSSI trajectory prefixes."""
import argparse
from collections import Counter
import math
from pathlib import Path

import habitat_sim
import numpy as np
from scipy.optimize import least_squares
from scipy.special import expit

from objectnav_floor_protocol import ROOT
from objectnav_rssi_sensor import PointRSSI
from run_objectnav_eval import RADIO_PYTHON, write
from run_objectnav_navmesh_pilot import digest, read, revision
from run_objectnav_vlfm_rssi_holdout import case_inputs, development_inputs
from run_objectnav_vlfm_rssi_pilot import radio_env
from run_objectnav_vlfm_rssi_prediction import (
    MIN_AP_CELLS, MIN_LATERAL_STD_M, PINS, SOURCE, ap_fit, observed_prefix,
)


REFERENCE_REVISION = "34521c3654732cafa7d3d84fa10361ad412c282f"
OBSERVATION_FLOOR_DBM = -95.
FLOG_EPSILON = .001
MAX_ALTERNATIONS = 30
PREFIXES = (25, 50, 100, 200)
METHODS = ("fixed_slope", "flog_port")


def flog_mean(params, xy):
    squared = np.sum((xy - params[2:])**2, axis=1)
    return params[0] - params[1] * np.log(squared + FLOG_EPSILON)


def flog_fit(xy, rssi):
    """Port the author's 2D mean, censored residual and alternating fit to SciPy."""
    readings = np.clip((np.asarray(rssi) - OBSERVATION_FLOOR_DBM) / -OBSERVATION_FLOOR_DBM, 0., 1.)
    detected = readings > 0.
    if np.count_nonzero(detected) < MIN_AP_CELLS:
        return None, "insufficient_cells"
    detected_xy = xy[detected]
    if np.linalg.svd(detected_xy - detected_xy.mean(axis=0), compute_uv=False)[-1] < (
            MIN_LATERAL_STD_M * math.sqrt(len(detected_xy))):
        return None, "insufficient_spread"
    center = np.average(xy, weights=readings, axis=0)
    initial = np.array([.6, .1, *center])

    def residual(params):
        model = flog_mean(params, xy)
        return (model - readings) * np.where(detected, 1., expit(50. * model))

    if not detected.all():
        away = center - xy[~detected].mean(axis=0)
        shift = (50. - 50. * readings.max()) * away / (np.linalg.norm(away) + .1)
        shifted = initial.copy()
        shifted[2:] += shift
        if np.linalg.norm(residual(shifted)) < np.linalg.norm(residual(initial)):
            initial = shifted

    params = initial
    for _ in range(MAX_ALTERNATIONS):
        p0, p1 = params[:2]
        position = least_squares(lambda ap: residual(np.r_[params[:2], ap]), params[2:],
                                 method="lm", max_nfev=200, ftol=1e-10, xtol=1e-10, gtol=1e-10).x
        scale = least_squares(lambda ab: residual(np.r_[ab, position]), params[:2],
                              method="lm", max_nfev=200, ftol=1e-10, xtol=1e-10, gtol=1e-10).x
        params = np.r_[scale, position]
        if not np.isfinite(params).all():
            return None, "nonfinite"
        if abs(scale[0]-p0) < .05 and abs(scale[1]-p1) < .005:
            if scale[1] <= 0.:
                return None, "nonpositive_decay"
            return params, "estimated"
    return None, "iteration_limit"


def run_case(inputs, row):
    path, geometry, task, _, _ = inputs
    trace = row["trace"]
    last = row["navigation"]["scored_actions"]
    positions = np.asarray(trace["positions"][:last + 1])
    with PointRSSI(RADIO_PYTHON, path, radio_env()) as sensor:
        readings = sensor.sample_many(task["floor"], positions.tolist())

    checkpoints = {str(n): n for n in PREFIXES if n <= last}
    checkpoints["last"] = last
    repeats, results, cells, cursor = {}, {}, {}, 0
    for key, end in checkpoints.items():
        if end not in repeats:
            cursor = observed_prefix(positions, readings, cursor, end, cells)
            xy = np.array([p for p, _ in cells.values()]).reshape(-1, 2)
            rss = np.array([v for _, v in cells.values()])
            fixed = ap_fit(xy, rss)
            published, status = flog_fit(xy, rss)
            estimates = {"fixed_slope": (fixed[:2].tolist() if fixed is not None else None),
                         "flog_port": (published[2:].tolist() if published is not None else None)}
            # Only the evaluator sees the true AP, after both estimates exist.
            anchor, = geometry["floors"][task["floor"]]["candidates"]
            truth = anchor["xyz"][0], anchor["xyz"][2]
            repeats[end] = {"actions": end, "observed_cells": len(cells), "ap_xz_truth": truth,
                            "detections_at_minus_95": int(np.count_nonzero(rss > OBSERVATION_FLOOR_DBM)),
                            "estimated_xz": estimates,
                            "flog_status": status,
                            "flog_parameters": published.tolist() if published is not None else None,
                            "error_m": {method: math.dist(point, truth) if point is not None else None
                                        for method, point in estimates.items()}}
        results[key] = repeats[end]
    return {"case": row["case"], "scene": row["scene"], "floor": task["floor"],
            "last_scored_action": last, "checkpoints": results}


def statistics(errors):
    if not errors:
        return {"estimates": 0}
    return {"estimates": len(errors), "median_m": float(np.median(errors)),
            "mean_m": float(np.mean(errors)), "p90_m": float(np.quantile(errors, .9)),
            "max_m": max(errors), "within_1m": sum(e <= 1. for e in errors),
            "within_2m": sum(e <= 2. for e in errors)}


def report(rows):
    series = {}
    for checkpoint in (*map(str, PREFIXES), "last"):
        included = [r["checkpoints"][checkpoint] for r in rows if checkpoint in r["checkpoints"]]
        errors = [item["error_m"] for item in included]
        paired = [e for e in errors if all(e[method] is not None for method in METHODS)]
        series[checkpoint] = {
            "available_trajectories": len(included),
            "flog_status": dict(Counter(item["flog_status"] for item in included)),
            "all_estimates": {method: statistics([e[method] for e in errors if e[method] is not None])
                              for method in METHODS},
            "paired_estimates": {method: statistics([e[method] for e in paired]) for method in METHODS},
            "paired_flog_better": sum(e["flog_port"] < e["fixed_slope"] for e in paired),
        }
    return {"tasks": len(rows), "tasks_by_scene": dict(Counter(r["scene"] for r in rows)),
            "different_ap_layouts": len({(r["scene"], r["floor"]) for r in rows}),
            "final_flog_estimated_layouts": len({(r["scene"], r["floor"]) for r in rows
                                               if r["checkpoints"]["last"]["error_m"]["flog_port"] is not None}),
            "checkpoints": series}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("scene", "summarize"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scene")
    args = parser.parse_args()
    out = args.out.resolve()
    if ROOT / "runtime" not in out.parents or habitat_sim.__version__ != "0.3.0":
        parser.error("Use Habitat 0.3.0 and a project runtime output")
    if any(digest(SOURCE / name) != checksum for name, checksum in PINS.items()):
        raise ValueError("Frozen 24-pair source changed")
    manifest = read(SOURCE / "manifest.json")
    _, _, scenes = development_inputs()
    baseline = {r["case"]: r for r in read(SOURCE / "results.json") if r["track"] == "no_signal"}
    if baseline.keys() != manifest["cases"].keys():
        raise ValueError("Frozen task identities differ")
    if args.phase == "scene":
        if args.scene not in scenes:
            parser.error("Select one frozen train scene")
        rows = [run_case(case_inputs(SOURCE, tag, case, scenes), baseline[tag])
                for tag, case in manifest["cases"].items() if case["scene"] == args.scene]
        write(out / f"{args.scene}.json", rows)
    else:
        rows = [r for name in sorted(scenes) for r in read(out / f"{name}.json")]
        if len(rows) != len(baseline) or {r["case"] for r in rows} != baseline.keys():
            raise ValueError("AP audit is missing a task")
        summary = {"execution_commit": revision(), "source_pins": PINS,
                   "profile_sha256": manifest["profile_sha256"], "model_revision": manifest["policy_revision"],
                   "reference_code_revision": REFERENCE_REVISION, "observation_floor_dbm": OBSERVATION_FLOOR_DBM,
                   "flog_epsilon": FLOG_EPSILON, "max_alternations": MAX_ALTERNATIONS,
                   "min_detection_cells": MIN_AP_CELLS, "min_lateral_std_m": MIN_LATERAL_STD_M,
                   **report(rows)}
        write(out / "summary.json", summary)


if __name__ == "__main__":
    main()
