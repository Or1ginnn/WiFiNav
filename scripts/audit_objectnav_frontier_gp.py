#!/usr/bin/env python3
"""Compare two spatial GP predictors with the frozen history baseline."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

import numpy as np
from scipy.linalg import cholesky, cho_solve, solve_triangular
from scipy.spatial.distance import cdist

from audit_objectnav_ap_location import OBSERVATION_FLOOR_DBM, REFERENCE_REVISION, flog_fit, flog_mean
from audit_objectnav_frontier_prediction import SCENES, SOURCE, THRESHOLD_DBM, commit, verified_json, write
from audit_objectnav_frontier_rssi_errors import (
    INPUTS_SHA256, MANIFEST_SHA256, PREDICTIONS_SHA256, TRAJECTORIES_SHA256, checked_pairs, inputs, predictions,
)
from objectnav_frontier_rssi import DISTANCE_SCALE_M, NEIGHBORS
from run_objectnav_vlfm_rssi_prediction import CELL_M, observed_prefix

# Freeze the search before examining the candidate labels. Fit using past measurements only.
LENGTHS_M = (1.5, .5, 4.)
NOISE_RATIOS = (.15, .02, .6)
VARIANCE_FLOOR = 4.
CHECKPOINTS = (25, 50, 100)
UNVISITED_M = .25
INTERVAL_Z = 1.645
METHODS = ("history", "gp", "wgppl")


class SpatialGP:
    def __init__(self, xy, observations):
        self.xy = xy
        size = len(xy)
        sq = cdist(xy, xy, "sqeuclidean")
        best = None
        for length in LENGTHS_M:
            corr = np.exp(-sq / (2 * length**2))
            for ratio in NOISE_RATIOS:
                corr.flat[::size + 1] = 1. + ratio
                lower = cholesky(corr, lower=True)
                alpha = cho_solve((lower, True), observations)
                quadratic = max(0., float(observations @ alpha))
                variance = max(VARIANCE_FLOOR, quadratic / size)
                loss = .5 * (quadratic / variance + size * math.log(variance)) + np.log(lower.diagonal()).sum()
                if best is None or loss < best[0]:
                    best = loss, length, ratio, variance, lower, alpha
        _, self.length, self.ratio, self.variance, self.lower, self.alpha = best

    def predict(self, queries):
        corr = np.exp(-cdist(self.xy, queries, "sqeuclidean") / (2 * self.length**2))
        fitted = solve_triangular(self.lower, corr, lower=True)
        variance = self.variance * (1. + self.ratio - np.sum(fitted**2, axis=0))
        return corr.T @ self.alpha, np.sqrt(variance.clip(0.))


def path_loss_dbm(params, xy):
    return OBSERVATION_FLOOR_DBM + (-OBSERVATION_FLOOR_DBM) * np.minimum(flog_mean(params, xy), params[0])


class Forecast:
    def __init__(self, cells):
        self.xy = np.asarray([xy for xy, _ in cells])
        self.readings = np.asarray([value for _, value in cells])
        self.mean = self.readings.mean()
        self.gp = SpatialGP(self.xy, self.readings - self.mean)
        self.ap, self.status = flog_fit(self.xy, self.readings)
        if self.ap is not None:
            trend = path_loss_dbm(self.ap, self.xy)
            self.residual = SpatialGP(self.xy, self.readings - trend)

    def predict(self, targets):
        gp_mean, gp_sd = self.gp.predict(targets)
        gp_mean += self.mean
        hybrid, hybrid_sd, prior = gp_mean, gp_sd, [None] * len(targets)
        if self.ap is not None:
            prior = path_loss_dbm(self.ap, targets)
            residual_mean, hybrid_sd = self.residual.predict(targets)
            hybrid = prior + residual_mean
        distance = cdist(targets, self.xy)
        near = np.argsort(distance, axis=1, kind="stable")[:, :NEIGHBORS]
        nearest = np.take_along_axis(distance, near, axis=1)
        weights = np.exp(-(nearest - nearest[:, :1]) / DISTANCE_SCALE_M)
        history = (self.readings[near] * weights).sum(axis=1) / weights.sum(axis=1)
        return [{"history": float(h), "gp": float(g), "gp_sd": float(gs), "wgppl": float(w), "wgppl_sd": float(ws),
                 "prior": None if p is None else float(p), "fit": self.status, "cells": len(self.xy),
                 "near_m": float(d)} for h, g, gs, w, ws, p, d
                in zip(history, gp_mean, gp_sd, hybrid, hybrid_sd, prior, nearest[:, 0])]


def fixed_queries(task, xy):
    """Only use archived early candidates that the robot has not visited by step 100."""
    if len(xy) <= CHECKPOINTS[-1]:
        return []
    queries = {}
    visited = xy[:CHECKPOINTS[-1] + 1]
    for decision in task["decisions"]:
        if decision["step"] > CHECKPOINTS[0]:
            break
        for i, c in enumerate(decision["candidates"], 1):
            raw = c["frontier_xz"]
            end = (c["endpoint_xyz"][0], c["endpoint_xyz"][2])
            if min(np.linalg.norm(visited - raw, axis=1).min(), np.linalg.norm(visited - end, axis=1).min()) <= UNVISITED_M:
                continue
            grid = tuple(math.floor(d / CELL_M) for d in raw)
            queries.setdefault(grid, {"shown_step": decision["step"], "ordinal": i, **c})
    return list(queries.values())


def score_task(prepared, archived, trace):
    case = prepared["case"]
    samples = prepared["samples_dbm"]
    xyz = np.asarray(trace[:len(samples)])
    fixed = fixed_queries(prepared, xyz[:, [0, 2]]) if len(xyz) else []
    snapshots = CHECKPOINTS if fixed else ()
    prior = {r["step"]: r["candidates"] for r in archived["decisions"]}
    decisions = {r["step"]: r for r in prepared["decisions"]}
    if list(decisions) != list(prior):
        raise ValueError(f"Decision sequence changed at {case}")
    cells, size, cursor = {}, 0, 0
    records, paired = [], []
    for step in sorted(set(decisions) | set(snapshots)):
        cursor = observed_prefix(xyz, samples, cursor, step, cells)
        if len(cells) != size:
            model = Forecast(list(cells.values()))
            size = len(cells)
        if step in decisions:
            d = decisions[step]
            if size != d["observed_cells"]:
                raise ValueError(f"Observed cells changed at {case}/{step}")
            candidates = list(checked_pairs(d["candidates"], prior[step]))
            scores = model.predict([c["frontier_xz"] for c in candidates])
            for i, (c, pred) in enumerate(zip(candidates, scores), 1):
                if abs(c["history_dbm"] - pred["history"]) > 1e-9:
                    raise ValueError(f"Frozen baseline did not reproduce at {case}/{step}/{i}")
                records.append({"case": case, "step": step, "ordinal": i, "truth": c["truth_dbm"],
                                "xz": c["frontier_xz"], **pred})
        if step in snapshots:
            scores = model.predict([c["frontier_xz"] for c in fixed])
            paired.extend({"case": case, "step": step, "shown_step": c["shown_step"], "ordinal": c["ordinal"],
                           "truth": c["truth_dbm"], "xz": c["frontier_xz"], **pred}
                          for c, pred in zip(fixed, scores))
    return {"case": case, "records": records, "fixed_targets": len(fixed), "paired": paired}


def run_scene(source, scene, output):
    frozen = predictions(source)
    manifest = verified_json(SOURCE / "manifest.json", MANIFEST_SHA256)
    traces = {r["case"]: r["trace"]["positions"]
              for r in verified_json(SOURCE / "results.json", TRAJECTORIES_SHA256) if r["track"] == "no_signal"}
    archived = {t["case"]: t for t in frozen["tasks"] if t["scene"] == scene}
    prepared = verified_json(inputs(source, scene), INPUTS_SHA256[scene])
    tasks = []
    for task in prepared["tasks"]:
        case = task["case"]
        tasks.append(score_task(task, archived.pop(case), traces[case]))
        print(case, len(tasks[-1]["records"]), tasks[-1]["fixed_targets"], flush=True)
    if archived or sum(len(t["records"]) for t in tasks) != frozen["per_scene"][scene]["points"]:
        raise ValueError(f"Cohort changed at {scene}")
    write(output, {"commit": commit(), "scene": scene, "input_sha256": INPUTS_SHA256[scene],
                   "source_revisions": {k: manifest[k] for k in ("profile_sha256", "policy_revision",
                                                                 "model_receipt_sha256", "pointnav_sha256")},
                   "tasks": tasks})


def metrics(rows):
    if not rows:
        return None
    weak = np.array([r["truth"] < THRESHOLD_DBM for r in rows])
    ground = np.array([r["truth"] for r in rows])
    result = {}
    for method in METHODS:
        value = np.array([r[method] for r in rows])
        error = np.abs(value - ground)
        safe = value >= THRESHOLD_DBM
        score = {"mae_db": float(error.mean()), "p90_db": float(np.quantile(error, .9)),
                 "false_safe": int(np.sum(safe & weak)), "false_weak": int(np.sum(~safe & ~weak))}
        if method != "history":
            width = INTERVAL_Z * np.array([r[method+"_sd"] for r in rows])
            confident_safe = value - width >= THRESHOLD_DBM
            confident_weak = value + width < THRESHOLD_DBM
            result_interval = {"decided": int(np.sum(confident_safe | confident_weak)),
                               "false_safe": int(np.sum(confident_safe & weak)),
                               "false_weak": int(np.sum(confident_weak & ~weak)),
                               "truth_inside_interval": int(np.sum(error <= width))}
            score["interval"] = result_interval
        result[method] = score
    return {"n": len(rows), "weak": int(np.sum(weak)), "fits": dict(Counter(r["fit"] for r in rows)), "methods": result}


def combine(directory, output):
    scenes = [json.loads((directory / f"{name}.json").read_bytes()) for name in SCENES]
    if any(p["commit"] != commit() or INPUTS_SHA256[p["scene"]] != p["input_sha256"] for p in scenes):
        raise ValueError("Incompatible batch")
    tasks = [t for p in scenes for t in p["tasks"]]
    records = [r for t in tasks for r in t["records"]]
    all_fixed = [r for t in tasks for r in t["paired"]]
    fixed_n = sum(t["fixed_targets"] for t in tasks)
    fixed_tasks = sum(bool(t["fixed_targets"]) for t in tasks)
    if (len(tasks), sum(bool(t["records"]) for t in tasks), len(records), fixed_n, fixed_tasks) != (24, 21, 5522, 42, 9):
        raise ValueError("Unexpected frozen sample size")
    paired = {}
    for step in CHECKPOINTS:
        rows = [r for r in all_fixed if r["step"] == step]
        if len(rows) != fixed_n:
            raise ValueError(f"Fixed queries missing at {step}")
        paired[str(step)] = {"metrics": metrics(rows), "median_cells": float(np.median([r["cells"] for r in rows])),
                             "median_near_m": float(np.median([r["near_m"] for r in rows]))}
    write(output, {"commit": commit(), "source_revisions": scenes[0]["source_revisions"],
                   "original_predictions_sha256": PREDICTIONS_SHA256, "source_manifest_sha256": MANIFEST_SHA256,
                   "source_trajectory_sha256": TRAJECTORIES_SHA256, "input_sha256": INPUTS_SHA256,
                   "upstream_wgppl": REFERENCE_REVISION, "threshold_dbm": THRESHOLD_DBM,
                   "gp": {"lengths_m": LENGTHS_M, "noise_ratios": NOISE_RATIOS, "variance_floor": VARIANCE_FLOOR,
                          "interval_z": INTERVAL_Z}, "overview": metrics(records),
                   "estimated_only": metrics([r for r in records if r["fit"] == "estimated"]),
                   "per_scene": {p["scene"]: metrics([r for t in p["tasks"] for r in t["records"]]) for p in scenes},
                   "fixed_tasks": fixed_tasks, "fixed_targets": fixed_n, "fixed_summary": paired, "tasks": tasks})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    run = sub.add_parser("scene")
    run.add_argument("source", type=Path)
    run.add_argument("scene", choices=SCENES)
    run.add_argument("output", type=Path)
    report = sub.add_parser("report")
    report.add_argument("directory", type=Path)
    report.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.operation == "scene":
        run_scene(args.source, args.scene, args.output)
    else:
        combine(args.directory, args.output)


if __name__ == "__main__":
    main()
