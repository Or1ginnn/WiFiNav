#!/usr/bin/env python3
"""Replay AP localization on a frozen ten-task HM3D development sample."""
import argparse
import ast
from collections import Counter
from contextlib import redirect_stdout
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
from scipy.optimize import least_squares

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_holdout_20261130/results"
BASELINE = ROOT / "runtime/diagnostics/objectnav_ap_location_20261201"
CALIBRATION = ROOT / "runtime/diagnostics/objectnav_vlfm_rssi_pilot_20261130/results"
PINS = {
    "manifest.json": "cd395498bbb47b195f9c74e980e64e1ad150838966e3b3aa04f1fda28202bfa5",
    "results.json": "20668e9f88f643972a786acaf1be7c825c37297449134cb007fa7cb727eadb04",
}
ROGUE_REVISION = "dfaf314c90dc57660a8c0f9aae71f18116479d26"
ROGUE_SHA = "19ae0109ac5e1325e882f1ee34f0506cf789f061a5a7ca4276f2979e36c0eceb"
OSMAG_REVISION = "0ec0ec8fe37a88d8112cb250483505bf89a6217f"
SEED = "wifinav-ap-20261201-v1"
REVIEW_CASE = "U3oQjwTuMX8.9195"
ANCHORS = ("4vwGX7U38Ux", "QVAA6zecMHu")
ANCHOR_POINTS = 128
CELL_M = .25
CHECKPOINTS = ("25", "50", "100", "200", "last")
MAX_REFINEMENTS = 10
EPSILON_M = .1
METHODS = ("rogue_expwcl", "osmag_walls", "osmag_los", "flog_port")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def require_hash(path, expected):
    if sha(path) != expected:
        raise ValueError(f"Changed frozen input: {path}")


def freeze(path):
    for name, expected in PINS.items():
        require_hash(SOURCE / name, expected)
    source = read(SOURCE / "manifest.json")
    by_layout = {}
    for key, case in source["cases"].items():
        geometry = SOURCE / key / "geometry.json"
        require_hash(geometry, case["geometry_sha256"])
        task, = read(geometry)["tasks"]
        by_layout.setdefault((case["scene"], task["floor"]), []).append(key)
    if len(by_layout) != 5 or sum(map(len, by_layout.values())) != 24:
        raise ValueError("Expected the original 24 tasks and five layouts")

    keep = []
    for (scene, floor), keys in sorted(by_layout.items()):
        ranked = sorted(keys, key=lambda k: (
            k != REVIEW_CASE, hashlib.sha256(f"{SEED}:{k}".encode()).digest()))
        archived = BASELINE / f"{scene}.json"
        for key in ranked[:2]:
            keep.append({"case": key, "scene": scene, "floor": floor,
                         "source": source["cases"][key], "prior_ap_sha256": sha(archived)})
    if len(keep) != 10 or REVIEW_CASE not in {row["case"] for row in keep}:
        raise ValueError("Frozen sample failed coverage")
    anchors = []
    for name in ANCHORS:
        anchor_file = CALIBRATION / f"{name}.geometry.json"
        geometry = read(anchor_file)
        if name in {row["scene"] for row in keep} or geometry["split"] != "train":
            raise ValueError("Calibration scene overlaps the evaluation sample")
        floor = sorted(geometry["floors"])[0]
        ap, = geometry["floors"][floor]["candidates"]
        if ap["id"] != "AP-01":
            raise ValueError("Expected frozen calibration AP-01")
        anchors.append({"scene": name, "floor": floor, "file": str(anchor_file.relative_to(ROOT)),
                        "sha256": sha(anchor_file)})

    fields = ("execution_commit", "policy_revision", "model_receipt_sha256", "pointnav_sha256",
              "profile_sha256", "habitat_sim", "split")
    write(path, {
        "selection": {"seed": SEED, "cases_per_layout": 2, "explicit_review_case": REVIEW_CASE},
        "source_pins": PINS, "source": {k: source[k] for k in fields}, "cases": keep,
        "calibration_anchors": anchors, "calibration_points_per_anchor": ANCHOR_POINTS,
        "cell_m": CELL_M, "checkpoints": CHECKPOINTS,
        "rogue_rover": {"revision": ROGUE_REVISION, "script_sha256": ROGUE_SHA,
                        "beta": .5, "rssi_relative_floor_db": 25., "min_detections": 3},
        "osmag": {"reference_revision": OSMAG_REVISION, "paper": "2508.10144v2",
                  "refinements": MAX_REFINEMENTS, "convergence_m": EPSILON_M,
                  "geometry": "complete HM3D structural mesh",
                  "ap_height": "benchmark mounting height",
                  "bounds": "axis-aligned floor-map extent"},
    })


def rogue_functions(path):
    """Load the unchanged published estimator and filter without the patrol CSV tooling."""
    require_hash(path, ROGUE_SHA)
    parts = ast.parse(path.read_text(), filename=str(path))
    wanted = {"apply_rssi_floor", "algo_exp_wcl"}
    functions = [node for node in parts.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
    if {n.name for n in functions} != wanted:
        raise ValueError("Pinned author functions are missing")
    namespace = {"np": np, "MIN_DETECTIONS": 3, "RSSI_RANGE_DB": 25.}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)

    def estimate(points, rssi):
        if len(rssi) < namespace["MIN_DETECTIONS"]:
            return None
        x, z, r = namespace["apply_rssi_floor"](points[:, 0], points[:, 2], rssi)
        return list(namespace["algo_exp_wcl"](x, z, r))

    return estimate


def floor_bounds(floor):
    tile = floor["map"]
    step = tile["meters_per_pixel"]
    lower = np.asarray(tile["first_center_xz"]) - step / 2
    return lower, lower + step * np.array([tile["width"], tile["height"]])


class StructuralRays:
    def __init__(self, geometry):
        from run_objectnav_ap_radio import semantic_geometry
        stem = geometry["source_ref"].removesuffix(".basis.glb")
        names = [f"data/scene_datasets/{stem}.semantic.{suffix}" for suffix in ("glb", "txt")]
        for name in names:
            require_hash(ROOT / name, geometry["source_sha256"][name])
        self.scene, self.tags, self.mesh_metadata = semantic_geometry(
            *(ROOT / name for name in names),
            allow_partial=geometry["config"].get("scope")=="v2_train10000" and Path(stem).name=="xAHnY3QzFUN",
        )
        self.config = geometry["config"]

    def links(self, source, receiver):
        ranges, groups = self.links_many([source], receiver)
        return ranges[0], groups

    def links_many(self, sources, receivers):
        """Trace every source-to-receiver pair, in source-major order."""
        from run_objectnav_ap_radio import habitat_to_glb
        from run_rss_multiwall_pilot import merge_hits, mesh_hits
        cfg = self.config
        tx = habitat_to_glb(sources, cfg["ap_height_above_floor_m"])
        rx = habitat_to_glb(receivers, cfg["rx_height_above_floor_m"])
        hits, ranges = mesh_hits(self.scene, self.tags, np.repeat(tx, len(rx), axis=0),
                                 np.tile(rx, (len(tx), 1)), cfg["ray_epsilon_m"],
                                 cfg["max_hits_per_ray"])
        groups = [merge_hits(ray, cfg["merge_distance_m"]) for ray in hits]
        return ranges.reshape(len(tx), len(rx)), groups

    def simulate(self, source, receiver):
        ranges, groups = self.links(source, receiver)
        loss = self.config["loss_db_per_crossing"]
        penalty = np.array([sum(max(loss[k] for k in labels) for _, labels in ray) for ray in groups])
        readings = np.round(self.config["reference_rss_1m_dbm"]
                            - 20 * np.log10(np.maximum(ranges, 1.)) - penalty, 2)
        return ranges, np.array(list(map(len, groups))), readings


def calibrate(ranges, counts, rssi):
    clear = counts == 0
    design = np.column_stack((np.ones(len(rssi)), -10 * np.log10(ranges)))
    solution, _, rank, _ = np.linalg.lstsq(design[clear], rssi[clear], rcond=None)
    if rank < 2 or clear.all():
        raise ValueError("Calibration requires varied clear links and blocked links")
    ref, decay = solution
    blocked = counts[~clear]
    loss = blocked @ (design[~clear] @ solution - rssi[~clear]) / (blocked @ blocked)
    if decay <= 0 or loss <= 0:
        raise ValueError("Calibration resulted in nonpositive loss")
    return float(ref), float(decay), float(loss)


def calibrate_anchors(manifest):
    from run_objectnav_ap_radio import floor_grid

    records = []
    for anchor in manifest["calibration_anchors"]:
        path = ROOT / anchor["file"]
        require_hash(path, anchor["sha256"])
        geometry = read(path)
        floor = geometry["floors"][anchor["floor"]]
        ap, = floor["candidates"]
        _, _, points = floor_grid(floor, .30)
        indices = np.unique(np.linspace(0, len(points) - 1, ANCHOR_POINTS, dtype=int))
        receivers = points[indices]
        distance, walls, signal = StructuralRays(geometry).simulate(ap["xyz"], receivers)
        records.append({**anchor, "anchor_xyz": ap["xyz"], "sample_xyz": receivers.tolist(),
                        "ranges_m": distance.tolist(), "walls": walls.tolist(), "rssi_dbm": signal.tolist()})
    ranges, walls, signal = (np.concatenate([row[key] for row in records])
                             for key in ("ranges_m", "walls", "rssi_dbm"))
    return calibrate(ranges, walls, signal), records


def osmag_estimate(points, rssi, floor_y, height_delta, bounds, params, count_walls):
    """Metric, single-floor adaptation of osmAG v2 equations 2–5 and Algorithm 1."""
    if len(rssi) < 3:
        return None, None, "insufficient_cells", []
    ref, decay, attenuation = params
    xy = points[:, [0, 2]]
    vertical = floor_y + height_delta - points[:, 1]

    def solve(corrected, seed):
        ranges = 10 ** ((ref - corrected) / (10 * decay))
        result = least_squares(
            lambda pos: np.sqrt(np.sum((xy - pos) ** 2, axis=1) + vertical ** 2) - ranges,
            np.clip(seed, *bounds), bounds=bounds, max_nfev=350)
        return result.x if result.success and np.isfinite(result.x).all() else None

    initial = solve(rssi, xy.mean(axis=0))
    if initial is None:
        return None, None, "solver_failed", []
    current = initial
    steps = [{"xz": current.tolist(), "obstructed_links": None}]
    for _ in range(MAX_REFINEMENTS):
        walls = count_walls([current[0], floor_y, current[1]], points)
        adjusted = solve(rssi + attenuation * walls, current)
        if adjusted is None:
            return initial.tolist(), None, "solver_failed", steps
        steps.append({"xz": adjusted.tolist(), "obstructed_links": int(np.count_nonzero(walls))})
        if np.linalg.norm(adjusted - current) < EPSILON_M:
            return initial.tolist(), adjusted.tolist(), "converged", steps
        current = adjusted
    return initial.tolist(), current.tolist(), "iteration_limit", steps


def run_case(row, trace, old, radio, receiver_data, rogue, params):
    task = row["case"]
    floor = receiver_data["floors"][row["floor"]]
    ap, = floor["candidates"]
    truth = [ap["xyz"][0], ap["xyz"][2]]
    bounds = floor_bounds(floor)
    last = trace["navigation"]["scored_actions"]
    points = np.asarray(trace["trace"]["positions"][:last + 1], dtype=float)
    _, blocked, readings = radio.simulate(ap["xyz"], points)
    heights = radio.config["ap_height_above_floor_m"] - radio.config["rx_height_above_floor_m"]

    def count_walls(source, receivers):
        _, groups = radio.links(source, receivers)
        return np.array(list(map(len, groups)))

    stages = {}
    for label, archive in old["checkpoints"].items():
        end = archive["actions"]
        expected = last if label == "last" else int(label)
        if end != expected or end > last or truth != archive["ap_xz_truth"]:
            raise ValueError(f"Archived task identity drift: {task}/{label}")
        prefix = points[:end + 1]
        _, indices = np.unique(np.floor(prefix[:, [0, 2]] / CELL_M), axis=0, return_index=True)
        indices.sort()
        if len(indices) != archive["observed_cells"]:
            raise ValueError(f"Archived observation grid drift: {task}/{label}")
        positions, signal = prefix[indices], readings[indices]
        exp = rogue(positions, signal)
        start, refined, status, steps = osmag_estimate(positions, signal, floor["y"], heights, bounds,
                                                       params, count_walls)
        guesses = {"rogue_expwcl": exp, "osmag_walls": refined, "osmag_los": start,
                   "flog_port": archive["estimated_xz"]["flog_port"]}
        stages[label] = {
            "actions": end, "observed_cells": len(indices), "ap_xz_truth": truth,
            "blocked_cells": int(np.count_nonzero(blocked[indices])),
            "estimated_xz": guesses, "error_m": {key: math.dist(point, truth) if point is not None else None
                                                 for key, point in guesses.items()},
            "osmag_status": status, "osmag_refinement": steps, "flog_status": archive["flog_status"],
            "rogue_status": "estimated" if exp is not None else "insufficient_cells",
        }

    return {"case": task, "scene": row["scene"], "floor": row["floor"],
            "map_key": f"{row['scene']}/{row['floor']}", "category": row["source"]["category"],
            "row": row["source"]["row"], "last_scored_action": last, "positions_xz": points[:, [0, 2]].tolist(),
            "rssi_dbm": readings.tolist(), "checkpoints": stages}


def score(errors):
    return {"estimated": len(errors), "median_m": float(np.median(errors)) if errors else None,
            "mean_m": float(np.mean(errors)) if errors else None,
            "max_m": max(errors, default=None), "within_1m": sum(e <= 1 for e in errors),
            "within_2m": sum(e <= 2 for e in errors)}


def summarize(cases):
    report = {}
    for label in CHECKPOINTS:
        stages = [row["checkpoints"][label] for row in cases if label in row["checkpoints"]]
        pairs = [s for s in stages if s["error_m"]["rogue_expwcl"] is not None
                 and s["error_m"]["osmag_walls"] is not None]
        report[label] = {
            "available_tasks": len(stages), "paired": len(pairs),
            "methods": {key: score([s["error_m"][key] for s in stages if s["error_m"][key] is not None])
                        for key in METHODS},
            "paired_methods": {key: score([s["error_m"][key] for s in pairs])
                               for key in ("rogue_expwcl", "osmag_walls")},
            "walls_improved": sum(s["error_m"]["osmag_los"] - s["error_m"]["osmag_walls"] > 1e-7
                                  for s in pairs),
            "walls_worsened": sum(s["error_m"]["osmag_walls"] - s["error_m"]["osmag_los"] > 1e-7
                                  for s in pairs),
            "osmag_status": dict(Counter(s["osmag_status"] for s in stages)),
        }
    return report


def run(manifest_path, rogue_file, output):
    import drjit as dr
    from run_objectnav_ap_radio import habitat_to_glb  # initializes LLVM Mitsuba variant

    dr.set_thread_count(2)
    manifest = read(manifest_path)
    if manifest["source_pins"] != PINS or len(manifest["cases"]) != 10:
        raise ValueError("Unexpected experiment manifest")
    for name, expected in PINS.items():
        require_hash(SOURCE / name, expected)
    rogue = rogue_functions(rogue_file)
    fitted, calibration = calibrate_anchors(manifest)
    traces = {r["case"]: r for r in read(SOURCE / "results.json") if r["track"] == "no_signal"}
    tasks = []
    active = None
    for row in manifest["cases"]:
        name = row["scene"]
        case = row["case"]
        path = SOURCE / case / "geometry.json"
        require_hash(path, row["source"]["geometry_sha256"])
        geometry = read(path)
        require_hash(ROOT / geometry["navmesh"], row["source"]["mesh_sha256"])
        if name != active:
            radio = StructuralRays(geometry)
            archived_path = BASELINE / f"{name}.json"
            require_hash(archived_path, row["prior_ap_sha256"])
            old = {r["case"]: r for r in read(archived_path)}
            active = name
        if radio.config != geometry["config"]:
            raise ValueError("One scene unexpectedly has several RSSI configurations")
        tasks.append(run_case(row, traces[case], old[case], radio, geometry, rogue, fitted))
        print(case, "complete", file=sys.stderr, flush=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    write(output, {"execution_commit": commit, "manifest_sha256": sha(manifest_path),
                   "source": manifest["source"], "calibration": {"reference_dbm": fitted[0],
                    "path_loss_exponent": fitted[1], "wall_loss_db": fitted[2], "anchors": calibration},
                   "summary": summarize(tasks), "tasks": tasks})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    jobs = parser.add_subparsers(dest="command", required=True)
    jobs.add_parser("freeze").add_argument("manifest", type=Path)
    replay = jobs.add_parser("run")
    for name in ("manifest", "rogue_source", "output"):
        replay.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.command == "freeze":
        freeze(args.manifest)
    else:
        with redirect_stdout(sys.stderr):
            run(args.manifest, args.rogue_source, args.output)


if __name__ == "__main__":
    main()
