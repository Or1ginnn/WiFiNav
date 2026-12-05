#!/usr/bin/env python3
"""Compare soft radio-link matching on a pinned batch of causal RSSI predictions."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import gzip
import json
from pathlib import Path
from statistics import mean

import numpy as np
from scipy.spatial.distance import cdist

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_frontier_prediction import commit, digest, verified_json, write
from audit_objectnav_rssi_anchor_proxy import supported_downward
from audit_objectnav_rssi_unknown_map import earliest_by_position
from audit_objectnav_rssi_unknown_scale import scene_cases
from objectnav_known_ap_csi import WEAK_DBM, path_loss

METHODS = ("history", "unknown_guard", "supported_downward", "matched_mean", "matched_median")


def weighted_median(values, weights):
    order = np.argsort(values, kind="stable")
    cumulative = np.cumsum(weights[order])
    return float(values[order[np.searchsorted(cumulative, cumulative[-1] * .5)]])


def reweight(local, ap, height, targets, past, readings):
    """Match nearby observations by ray alignment and the visible parts of both links."""
    n = len(targets)
    distances = cdist(targets, past)
    hits, _ = local.trace(ap[None], np.concatenate((targets, past)))
    bridge_hits, bridge_unknown = local.trace(targets, past)
    rays = np.concatenate((targets, past)) - ap
    ranges = np.linalg.norm(rays, axis=1)
    directions = rays / np.maximum(ranges[:, None], 1.e-9)
    ray_gap = cdist(directions[:n], directions[n:]) * np.minimum(ranges[:n, None], ranges[None, n:])
    crossing_gap = abs(hits[0, :n, None] - hits[0, None, n:])
    cost = distances / 1.5 + 1.25 * bridge_hits + bridge_unknown / 1.5 + ray_gap / .75 + .5 * crossing_gap
    weights = np.exp(-(cost - cost.min(axis=1, keepdims=True)))
    weights /= weights.sum(axis=1, keepdims=True)
    transported = readings[None] + path_loss(ap, past, height)[None] - path_loss(ap, targets, height)[:, None]
    nearest = distances.argmin(axis=1)
    return weights, transported, distances, bridge_hits, bridge_unknown, nearest


def replay(batch, scene, manifest_sha, output, frozen=None):
    manifest = verified_json(batch / "manifest.json", manifest_sha)
    directory = batch / f"{scene}.capture"
    radio_path = batch / f"{scene}.radio/scores.json"
    archive = json.loads(radio_path.read_bytes())
    maps_receipt = verified_json(directory / "capture.json", archive["capture_sha256"])
    if maps_receipt["manifest_sha256"] != manifest_sha or archive["commit"] != manifest["commit"]:
        raise ValueError("Input receipt mismatch")
    by_case = defaultdict(lambda: defaultdict(list))
    for row in archive["rows"]:
        by_case[row["case"]][row["step"]].append(row)
    output_rows = []
    for case, spec, geometry, _ in scene_cases(batch, scene):
        if not by_case[case]:
            continue
        floor = geometry["floors"][spec["floor"]]
        ap = np.asarray(floor["candidates"][0]["xyz"])[::2]
        cfg = geometry["config"]
        height = cfg["ap_height_above_floor_m"] - cfg["rx_height_above_floor_m"]
        poses = [r for r in archive["attempts"][case] if r["received"]]
        steps = [r["step"] for r in poses]
        positions = np.array([r["position_xyz"][::2] for r in poses]).reshape(-1, 2)
        rssi = np.array([r["rssi_dbm"] for r in poses])
        path = directory / f"{case}.map.jsonl.gz"
        if digest(path) != maps_receipt["cases"][case]["map_sha256"]:
            raise ValueError("Local map changed")
        with gzip.open(path, "rt") as stream:
            for raw in stream:
                step, snapshot = json.loads(raw)
                group = by_case[case].pop(step, [])
                if not group:
                    continue
                count = bisect_right(steps, step)
                if any(r["packets"] != count for r in group):
                    raise ValueError("No longer the same packet prefix")
                targets = np.array([r["xyz"][::2] for r in group])
                fit = reweight(ObservedMap(snapshot), ap, height, targets, positions[:count], rssi[:count]) if count else None
                for i, r in enumerate(group):
                    values = r["predictions"].copy()
                    values.update(dict.fromkeys(METHODS[2:], values["unknown_guard"]))
                    if count:
                        weights, transported, distances, hits, unknown, nearest = fit
                        j = nearest[i]
                        anchor = {"distance_dbm": values["unknown_guard"], "nearest_dbm": transported[i, j],
                                  "nearest_m": distances[i, j], "nearest_bridge_hits": hits[i, j],
                                  "nearest_bridge_unknown_m": unknown[i, j]}
                        values.update(supported_downward=float(supported_downward(anchor)),
                                      matched_mean=float(weights[i] @ transported[i]),
                                      matched_median=weighted_median(transported[i], weights[i]))
                    retained = METHODS if frozen is None else (*METHODS[:3], frozen["method"])
                    output_rows.append({**r, "predictions": {m: values[m] for m in retained}})
        if by_case[case]:
            raise ValueError("Missing map steps")
    if len(output_rows) != len(archive["rows"]):
        raise ValueError("Candidate count changed")
    write(output, {"commit": commit(), "source_commit": manifest["commit"], "manifest_sha256": manifest_sha,
                   "scene": scene, "archive_sha256": digest(radio_path), "methods": list(retained) if output_rows else
                   list(METHODS if frozen is None else (*METHODS[:3], frozen["method"])), "rows": output_rows})


def metrics(rows, methods):
    labeled = [r for r in rows if r["packets"] and r["truth_dbm"] is not None]
    weak = sum(r["truth_dbm"] < WEAK_DBM for r in labeled)
    result = {"n": len(labeled), "weak": weak, "methods": {}}
    if not labeled:
        return result
    gt = np.array([r["truth_dbm"] for r in labeled])
    for m in methods:
        predicted = np.array([r["predictions"][m] for r in labeled])
        err = abs(predicted - gt)
        result["methods"][m] = {"within3": int((err <= 3.).sum()), "within5": int((err <= 5.).sum()),
                                "mae": float(err.mean()), "weak_mae": float(err[gt < WEAK_DBM].mean()) if weak else None,
                                "miss": int(((gt < WEAK_DBM) & (predicted >= WEAK_DBM)).sum()),
                                "false_alarm": int(((gt >= WEAK_DBM) & (predicted < WEAK_DBM)).sum())}
    return result


def finish(records, target):
    parts = [json.loads(p.read_bytes()) for p in sorted(records.glob("*.json"))]
    scopes = {(p["commit"], p["manifest_sha256"], tuple(p["methods"])) for p in parts}
    if len(scopes) != 1:
        raise ValueError("Mixed replay versions")
    code, pin, methods = scopes.pop()
    rows = [row for part in parts for row in part["rows"]]
    write(target, {"commit": code, "manifest_sha256": pin, "methods": methods,
                   "candidates": len(rows), "with_packets": sum(r["packets"] > 0 for r in rows),
                   "finite_reference": sum(r["truth_dbm"] is not None for r in rows),
                   "all": metrics(rows, methods), "earliest_per_position": metrics(earliest_by_position(rows), methods),
                   "by_scene": {p["scene"]: metrics(p["rows"], methods) for p in parts}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scene")
    mode.add_argument("--records", type=Path)
    parser.add_argument("--manifest-sha")
    parser.add_argument("--frozen-rule", type=Path)
    args = parser.parse_args()
    if args.scene:
        frozen = json.loads(args.frozen_rule.read_bytes()) if args.frozen_rule else None
        if frozen is not None and (frozen["method"] not in METHODS[3:] or frozen["script_sha256"] != digest(Path(__file__))):
            raise ValueError("Frozen prediction code changed")
        replay(args.batch, args.scene, args.manifest_sha, args.output, frozen)
    else:
        finish(args.records, args.output)
