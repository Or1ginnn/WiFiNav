#!/usr/bin/env python3
"""Compare Ma's original refinement and a bounded grid solver on the same ten tasks."""
import argparse
import math
from pathlib import Path
import subprocess

import numpy as np

from audit_objectnav_ap_reproduction import (
    CELL_M, ROOT, SOURCE, StructuralRays, floor_bounds, osmag_estimate,
    read, require_hash, score, write,
)

PRIOR = ROOT / "runtime/diagnostics/objectnav_ap_reproduction_20261201"
SOURCE_MANIFEST_SHA = "85a30b1cbba984f226dad7c237ddf3ee99d38c933033046187de3d4f6eec4e83"
SOURCE_RESULTS_SHA = "bd899ee3244f6369199e6859be83ee517525c97958d3a0ff4e06c84959ef3d5c"
COARSE_STEP_M = .35
FINE_STEP_M = .0875
FINE_RADIUS_M = .35
SEED_SEPARATION_M = .75
SEEDS = 5
RAY_BATCH = 64
ERROR_TIE_M = 1e-7


def grid_estimate(positions, rssi, bounds, floor_y, params, radio, previous):
    """Search Ma's calibrated RSSI model over a fixed floor rectangle."""
    if len(rssi) < 3:
        return None, {"status": "insufficient_cells"}
    ref, decay, wall_loss = params

    def squared_residuals(candidates):
        errors = []
        for start in range(0, len(candidates), RAY_BATCH):
            x, z = candidates[start:start + RAY_BATCH].T
            sources = np.column_stack((x, np.full(len(x), floor_y), z))
            ranges, crossings = radio.links_many(sources, positions)
            wall_counts = np.fromiter(map(len, crossings), dtype=int).reshape(ranges.shape)
            predicted = ref - 10 * decay * np.log10(ranges) - wall_loss * wall_counts
            errors.extend(np.mean((predicted - rssi) ** 2, axis=1))
        return np.asarray(errors)

    winner, residual, grid = search_grid(bounds, squared_residuals)
    before_rmse = None
    if previous is not None:
        before_error = squared_residuals(np.asarray([previous]))[0]
        before_rmse = math.sqrt(before_error)
        if before_error <= residual:
            winner, residual = np.asarray(previous), before_error
    if not np.isfinite(residual):
        raise ValueError("Nonfinite RSSI error during grid search")
    return winner.tolist(), {
        "status": "estimated", "before_rssi_rmse_db": before_rmse,
        "after_rssi_rmse_db": math.sqrt(residual), **grid,
    }


def search_grid(bounds, squared_residuals):
    """Score a coarse grid, then refine spatially distinct promising regions."""
    axes = [np.linspace(lo, hi, math.ceil((hi - lo) / COARSE_STEP_M) + 1)
            for lo, hi in zip(*bounds)]
    coarse = np.stack(np.meshgrid(*axes), axis=-1).reshape(-1, 2)
    coarse_errors = squared_residuals(coarse)
    centers = []
    for pos in coarse[np.argsort(coarse_errors, kind="stable")]:
        if all(np.linalg.norm(pos - other) >= SEED_SEPARATION_M for other in centers):
            centers.append(pos)
        if len(centers) == SEEDS:
            break

    half_width = round(FINE_RADIUS_M / FINE_STEP_M)
    axis = np.arange(-half_width, half_width + 1) * FINE_STEP_M
    offsets = np.stack(np.meshgrid(axis, axis), axis=-1).reshape(-1, 2)
    local = np.asarray(centers)[:, None, :] + offsets[None, :, :]
    fine = np.unique(np.clip(local, *bounds).reshape(-1, 2), axis=0)
    candidates = np.concatenate((coarse, fine))
    residuals = np.concatenate((coarse_errors, squared_residuals(fine)))
    best = int(np.argmin(residuals))
    winner, residual = candidates[best], residuals[best]
    return winner, residual, {"coarse_points": len(coarse), "fine_points": len(fine),
                               "refinement_centers_xz": np.asarray(centers).tolist()}


def compare_case(archived, trace, geometry, radio, params):
    floor = geometry["floors"][archived["floor"]]
    bounds = floor_bounds(floor)
    ap, = floor["candidates"]
    actions = archived["last_scored_action"]
    if actions != trace["navigation"]["scored_actions"]:
        raise ValueError(f"Scored length drift: {archived['case']}")
    xyz = np.asarray(trace["trace"]["positions"][:actions + 1], dtype=float)
    signal = np.asarray(archived["rssi_dbm"])
    _, _, regenerated = radio.simulate(ap["xyz"], xyz)
    if not np.array_equal(signal, regenerated):
        raise ValueError(f"RSSI replay mismatch: {archived['case']}")

    height_delta = radio.config["ap_height_above_floor_m"] - radio.config["rx_height_above_floor_m"]

    def count_walls(pos, receivers):
        _, groups = radio.links(pos, receivers)
        return np.array(list(map(len, groups)))

    checkpoints = {}
    for label, past in archived["checkpoints"].items():
        end = past["actions"] + 1
        _, indices = np.unique(np.floor(xyz[:end, [0, 2]] / CELL_M), axis=0, return_index=True)
        indices.sort()
        if len(indices) != past["observed_cells"]:
            raise ValueError(f"Observation count drift: {archived['case']}/{label}")
        positions, rssi = xyz[indices], signal[indices]
        _, before, status, _ = osmag_estimate(positions, rssi, floor["y"], height_delta,
                                              bounds, params, count_walls)
        if before != past["estimated_xz"]["osmag_walls"] or status != past["osmag_status"]:
            raise ValueError(f"Original Ma result changed: {archived['case']}/{label}")
        after, search = grid_estimate(positions, rssi, bounds, floor["y"], params, radio, before)
        truth = past["ap_xz_truth"]
        guesses = {"ma_before": before, "ma_after": after}
        checkpoints[label] = {
            "actions": past["actions"], "observed_cells": len(indices), "blocked_cells": past["blocked_cells"],
            "ap_xz_truth": truth, "estimated_xz": guesses, "before_status": status, "grid": search,
            "error_m": {m: math.dist(guess, truth) if guess is not None else None for m, guess in guesses.items()},
        }
    return {**archived, "checkpoints": checkpoints}


def summarize(tasks, labels):
    summary = {}
    for label in labels:
        errors = [row["checkpoints"][label]["error_m"] for row in tasks if label in row["checkpoints"]]
        differences = [e["ma_before"] - e["ma_after"] for e in errors if None not in e.values()]
        summary[label] = {
            "available_tasks": len(errors), "paired": len(differences),
            "improved": sum(d > ERROR_TIE_M for d in differences),
            "worsened": sum(d < -ERROR_TIE_M for d in differences),
            "unchanged": sum(abs(d) <= ERROR_TIE_M for d in differences),
            "methods": {method: score([error[method] for error in errors if error[method] is not None])
                        for method in ("ma_before", "ma_after")},
        }
    return summary


def run(out):
    import drjit as dr

    require_hash(PRIOR / "manifest.json", SOURCE_MANIFEST_SHA)
    require_hash(PRIOR / "results.json", SOURCE_RESULTS_SHA)
    manifest = read(PRIOR / "manifest.json")
    archived = read(PRIOR / "results.json")
    for name, digest in manifest["source_pins"].items():
        require_hash(SOURCE / name, digest)

    entries = {row["case"]: row for row in manifest["cases"]}
    traces = {row["case"]: row for row in read(SOURCE / "results.json") if row["track"] == "no_signal"}
    params = tuple(archived["calibration"][key] for key in ("reference_dbm", "path_loss_exponent", "wall_loss_db"))
    cases = archived["tasks"]
    if len(cases) != 10 or set(entries) != {row["case"] for row in cases}:
        raise ValueError("Expected the exact source cohort of ten tasks")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dr.set_thread_count(2)
    active, tasks = None, []
    for row in cases:
        key = row["case"]
        entry = entries[key]["source"]
        path = SOURCE / key / "geometry.json"
        require_hash(path, entry["geometry_sha256"])
        geometry = read(path)
        if active != row["scene"]:
            radio = StructuralRays(geometry)
            active = row["scene"]
        task = compare_case(row, traces[key], geometry, radio, params)
        tasks.append(task)
        end = task["checkpoints"]["last"]["error_m"]
        print(f"{key}  {end['ma_before']:.3f} m -> {end['ma_after']:.3f} m", flush=True)
    write(out, {
        "execution_commit": commit, "manifest_sha256": SOURCE_MANIFEST_SHA,
        "source_results_sha256": SOURCE_RESULTS_SHA, "source": manifest["source"],
        "calibration": {k: v for k,v in archived["calibration"].items() if k != "anchors"},
        "grid_settings": {"coarse_step_m": COARSE_STEP_M, "fine_step_m": FINE_STEP_M,
                          "fine_radius_m": FINE_RADIUS_M, "seeds": SEEDS,
                          "seed_separation_m": SEED_SEPARATION_M, "keep_original_candidate": True,
                          "objective": "mean_squared_rssi_residual_db2", "geometry": "complete HM3D structural mesh"},
        "summary": summarize(tasks, manifest["checkpoints"]), "tasks": tasks,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
