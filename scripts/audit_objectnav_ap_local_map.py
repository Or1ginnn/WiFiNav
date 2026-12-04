#!/usr/bin/env python3
"""Compare RSSI-only, depth-observed and full-map AP localization on frozen prefixes."""
import argparse
from base64 import b64decode
import math
from pathlib import Path
import subprocess

import numpy as np
from scipy.special import log_ndtr

from audit_objectnav_ap_grid import RAY_BATCH, search_grid
from audit_objectnav_ap_reproduction import CELL_M, StructuralRays, require_hash, score, sha, write
from audit_objectnav_vlfm_maps import MANIFEST_SHA, PRIOR, PRIOR_SHA, ROOT, SOURCE, STEPS, verified_json

METHODS = ("rssi_only", "local_map", "full_map", "rogue_expwcl")
SEARCH_MARGIN_M = 8.
RADIO_HEIGHT_DIFFERENCE_M = 1.
RAY_STEP_M = .10
MERGE_OBSTACLE_GAP_M = .20
UNKNOWN_WALL_SPACING_M = 2.
RESIDUAL_SIGMA_DB = 3.


class ObservedMap:
    """The map is indexed by 0 unknown, 1 observed clear, 2 observed obstacle."""

    def __init__(self, data):
        self.cells = np.frombuffer(b64decode(data["state_b64"]), dtype=np.uint8).reshape(data["shape"])
        if not np.isin(self.cells, [0,1,2]).all():
            raise ValueError("Unexpected observation state")
        self.origin = np.asarray(data["first_center_xz"])
        axis = np.asarray([data["column_step_xz"], data["row_step_xz"]])
        self.project = np.linalg.inv(axis)

    def trace(self, sources, receivers, *, occupied_length=False):
        sx = (sources - self.origin) @ self.project
        rx = (receivers - self.origin) @ self.project
        widths = np.linalg.norm(sources[:, None, :] - receivers[None, :, :], axis=-1)
        count = max(1, math.ceil(widths.max() / RAY_STEP_M))
        index = np.arange(count)
        u = (index + .5) / count
        shape = (slice(None),None,None)
        cols = np.rint((1-u)*sx[shape + (0,)] + u*rx[None,:,None,0]).astype(int)
        rows = np.rint((1-u)*sx[shape + (1,)] + u*rx[None,:,None,1]).astype(int)
        height, width = self.cells.shape
        inside = (rows >= 0) & (cols >= 0) & (rows < height) & (cols < width)
        state = np.where(inside, self.cells[rows.clip(0,height-1), cols.clip(0,width-1)], 0)
        obstacle = state == 2
        previous = np.full(state.shape, -count, dtype=int)
        previous[...,1:] = np.maximum.accumulate(np.where(obstacle, index, -count), axis=-1)[...,:-1]
        length = widths / count
        starts = obstacle & ((previous < 0) | ((index - previous - 1) * length[...,None] > MERGE_OBSTACLE_GAP_M))
        crossings = np.count_nonzero(starts,axis=-1)
        unknown = np.count_nonzero(state == 0,axis=-1) * length
        if occupied_length:
            return crossings, unknown, np.count_nonzero(obstacle,axis=-1) * length
        return crossings, unknown


def unknown_marginal_loss(residual_db, attenuation_span_db):
    """Marginalize a uniform unobserved loss, with Gaussian RSSI error."""
    z0 = residual_db / RESIDUAL_SIGMA_DB
    z1 = (residual_db + attenuation_span_db) / RESIDUAL_SIGMA_DB
    # Use the complementary tail for large positive z to avoid subtracting 1 from 1.
    hi = log_ndtr(np.where(z0 > 0, -z0, z1))
    lo = log_ndtr(np.where(z0 > 0, -z1, z0))
    log_mass = hi + np.log(-np.expm1(np.minimum(lo-hi,-1e-15)))
    mixture = np.log(np.maximum(attenuation_span_db,1e-8)) - log_mass
    gaussian = .5*z0**2 + math.log(RESIDUAL_SIGMA_DB * math.sqrt(2*math.pi))
    return np.where(attenuation_span_db > 1e-8, mixture, gaussian)


def fit_grid(positions, rssi, local, start_y, radio, params):
    bounds = (positions.min(axis=0) - SEARCH_MARGIN_M, positions.max(axis=0) + SEARCH_MARGIN_M)
    ref, decay, wall_loss = params
    receivers = np.column_stack((positions[:,0], np.full(len(positions), start_y), positions[:,1]))
    vertical = radio.config["ap_height_above_floor_m"] - radio.config["rx_height_above_floor_m"]
    if vertical != RADIO_HEIGHT_DIFFERENCE_M:
        raise ValueError("Declared common height difference changed")

    def evaluate(method, candidates):
        errors = []
        for start in range(0,len(candidates),RAY_BATCH):
            xy = candidates[start:start+RAY_BATCH]
            delta = xy[:,None,:] - positions[None,:,:]
            ranges = np.sqrt(np.sum(delta**2,axis=-1) + vertical**2)
            clear = ref - 10*decay*np.log10(ranges)
            if method == "local_map":
                count, unknown = local.trace(xy,positions)
                residual = rssi - (clear - wall_loss*count)
                nll = unknown_marginal_loss(residual, wall_loss*unknown/UNKNOWN_WALL_SPACING_M)
                errors.extend(nll.mean(axis=-1))
            else:
                if method == "full_map":
                    transmitters = np.column_stack((xy[:,0],np.full(len(xy),start_y),xy[:,1]))
                    _, rays = radio.links_many(transmitters, receivers)
                    count = np.fromiter(map(len,rays),dtype=int).reshape(ranges.shape)
                    clear = clear - wall_loss*count
                errors.extend(np.mean((clear - rssi)**2,axis=-1))
        return np.asarray(errors)

    xy, metadata = {}, {}
    for method in METHODS[:3]:
        best, objective, search = search_grid(bounds,lambda candidates: evaluate(method,candidates))
        if not np.isfinite(objective):
            raise ValueError(f"Invalid candidate objective for {method}")
        xy[method] = best.tolist()
        metadata[method] = {"objective": float(objective), "grid": search}
    hit, unknown = local.trace(np.array([xy["local_map"]]), positions)
    metadata["local_map"]["mean_unknown_ray_m"] = float(unknown.mean())
    metadata["local_map"]["links_with_obstacle_evidence"] = int(np.count_nonzero(hit))
    metadata["local_map"]["links_with_unknown"] = int(np.count_nonzero(unknown))
    return xy, metadata, bounds


def run(maps_file, output):
    import drjit as dr
    import json

    dr.set_thread_count(2)
    manifest = verified_json(PRIOR / "manifest.json", MANIFEST_SHA)
    prior = verified_json(PRIOR / "results.json", PRIOR_SHA)
    maps = json.loads(maps_file.read_bytes())
    if maps["source_manifest_sha256"] != MANIFEST_SHA or maps["source_results_sha256"] != PRIOR_SHA:
        raise ValueError("Map archive came from another cohort")
    entries = {r["case"]:r for r in manifest["cases"]}
    snapshots = {r["case"]:r for r in maps["tasks"]}
    if len(snapshots) != 10 or set(snapshots) != set(entries):
        raise ValueError("Expected snapshots from the exact ten tasks")
    params = tuple(prior["calibration"][k] for k in ("reference_dbm","path_loss_exponent","wall_loss_db"))
    output_tasks = []
    active = None
    for task in prior["tasks"]:
        key, name = task["case"], task["scene"]
        observation = snapshots[key]
        if active != name:
            geometry = verified_json(SOURCE / key / "geometry.json",entries[key]["source"]["geometry_sha256"])
            radio = StructuralRays(geometry)
            active = name
        checkpoints = {}
        for step, observed in observation["checkpoints"].items():
            archive = task["checkpoints"][step]
            end = archive["actions"] + 1
            path = np.asarray(task["positions_xz"][:end])
            _, indices = np.unique(np.floor(path/CELL_M),axis=0,return_index=True)
            indices.sort()
            if len(indices) != archive["observed_cells"]:
                raise ValueError(f"RSSI observation count changed at {key}/{step}")
            rssi = np.asarray(task["rssi_dbm"])[indices]
            xy, diagnostics, bounds = fit_grid(path[indices],rssi,ObservedMap(observed),
                                                observation["start_xyz"][1],radio,params)
            xy["rogue_expwcl"] = archive["estimated_xz"]["rogue_expwcl"]
            truth = archive["ap_xz_truth"]
            checkpoints[step] = {
                "actions": archive["actions"], "rssi_cells": len(indices),
                "ap_xz_truth": truth, "estimated_xz": xy, "map": observed, "diagnostics":diagnostics,
                "search_bounds": [point.tolist() for point in bounds],
                "truth_in_search_bounds": bool(np.all((truth >= bounds[0]) & (truth <= bounds[1]))),
                "error_m": {method: math.dist(point,truth) if point is not None else None
                            for method,point in xy.items()},
            }
        if set(checkpoints) != {str(n) for n in STEPS if str(n) in task["checkpoints"]}:
            raise ValueError(f"Unexpected checkpoint coverage for {key}")
        output_tasks.append({**task,"checkpoints":checkpoints,
                             "max_replay_position_error_m":observation["max_replay_position_error_m"]})
        print(key, {step: {m: round(e,3) if e is not None else None for m,e in v["error_m"].items()}
                    for step,v in checkpoints.items()},flush=True)

    summary = {}
    for step in map(str,STEPS):
        rows = [t["checkpoints"][step] for t in output_tasks if step in t["checkpoints"]]
        paired = [r["error_m"] for r in rows]
        summary[step] = {
            "available_tasks": len(rows),
            "total_tasks": len(output_tasks),
            "truth_in_search_bounds": sum(row["truth_in_search_bounds"] for row in rows),
            "methods": {m:score([row[m] for row in paired if row[m] is not None]) for m in METHODS},
            "local_improved_vs_rssi_grid": sum(r["local_map"] < r["rssi_only"] - 1e-7 for r in paired),
            "local_worsened_vs_rssi_grid": sum(r["local_map"] > r["rssi_only"] + 1e-7 for r in paired),
        }
    write(output,{
        "execution_commit": subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
        "map_capture_commit":maps["execution_commit"],"maps_sha256":sha(maps_file),
        "source_manifest_sha256":MANIFEST_SHA,"source_results_sha256":PRIOR_SHA,"source":manifest["source"],
        "calibration":dict(zip(("reference_dbm","path_loss_exponent","wall_loss_db"),params)),
        "settings":{"searched_margin_m":SEARCH_MARGIN_M,"height_difference_m":RADIO_HEIGHT_DIFFERENCE_M,
                    "ray_step_m":RAY_STEP_M,"obstacle_merge_m":MERGE_OBSTACLE_GAP_M,
                    "unknown_wall_spacing_m":UNKNOWN_WALL_SPACING_M,"rssi_sigma_db":RESIDUAL_SIGMA_DB},
        "summary":summary,"tasks":output_tasks,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("maps",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    run(args.maps,args.output)
