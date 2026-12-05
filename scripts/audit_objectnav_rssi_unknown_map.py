#!/usr/bin/env python3
"""Replay the known-AP RSSI pairs with a single, frozen unknown-map guard."""
import argparse
from bisect import bisect_right
import gzip
import json
from pathlib import Path

import numpy as np
from scipy.spatial.distance import cdist

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_frontier_prediction import commit, digest, verified_json, write
from audit_objectnav_known_ap_csi import EXPECTED_CANDIDATES, EXPECTED_TASKS, OBSTRUCTION, read, scene_inputs
from objectnav_known_ap_csi import REFERENCE_DBM, WEAK_DBM, path_loss

SUMMARY_SHA = "8b757cdf3a3d0e56f3344607480a3f0a2b5dfac7cccad1673fad60d3517844d6"
UNKNOWN_CUTOFF = .5
METHODS = ("history", "local_map", "unknown_guard")


def guarded_prediction(history, local_map, unknown_fraction):
    return np.where((unknown_fraction >= UNKNOWN_CUTOFF) & (local_map > history), history, local_map)


def step_predictions(local, ap, height, past, readings, targets):
    loss = path_loss(ap, targets, height)
    if not len(past):
        return np.broadcast_to(REFERENCE_DBM - loss, (len(METHODS), len(targets))), [None] * len(targets)
    residual = readings + path_loss(ap, past, height)
    weights = np.exp(-cdist(targets, past) / 1.5)
    weights /= weights.sum(axis=1, keepdims=True)
    history = weights @ residual - loss
    # Use the full decision batch and historical sites. They define the original ray sample density.
    hits, unknown = local.trace(ap[None, :], np.concatenate((past, targets)))
    correction = -5. * (hits[0, len(past):] - weights @ hits[0, :len(past)])
    local_map = history + correction
    span = np.linalg.norm(targets - ap, axis=1)
    unknown_fraction = np.divide(unknown[0, len(past):], span,
                                 out=np.zeros(len(targets)), where=span > 0)
    return np.array([history, local_map, guarded_prediction(history, local_map, unknown_fraction)]), unknown_fraction


def prediction_rows(case, scene, floor, decisions, samples, map_path):
    """Use only received history and the saved map for the decision being predicted."""
    steps = [r["step"] for r in samples if r["received"]]
    past = np.asarray([r["position_xyz"][::2] for r in samples if r["received"]]).reshape(-1, 2)
    readings = np.array([r["rssi_dbm"] for r in samples if r["received"]])
    ap = np.asarray(floor["ap_xyz"])[::2]
    height = floor["height_m"]
    if not decisions:
        return []
    rows = []
    with gzip.open(map_path, "rt") as stream:
        maps = iter(stream)
        for step, options in decisions:
            for raw in maps:
                map_step, snapshot = json.loads(raw)
                if map_step >= step:
                    break
            else:
                raise ValueError("Missing local map")
            if map_step != step:
                raise ValueError("Local map step differs from candidate step")
            count = bisect_right(steps, step)
            targets = np.asarray([option["xyz"][::2] for option in options])
            predictions, unknown = step_predictions(ObservedMap(snapshot), ap, height, past[:count],
                                                    readings[:count], targets)
            for ordinal, (option, values, fraction) in enumerate(zip(options, predictions.T, unknown, strict=True), 1):
                rows.append({"case": case, "scene": scene, "step": step, "ordinal": ordinal,
                             **option, "packets": count,
                             "ap_unknown_fraction": None if fraction is None else float(fraction),
                             "predictions": {key: float(v) for key, v in zip(METHODS, values, strict=True)}})
    return rows


def summarize(rows):
    result = {"candidates": len(rows), "no_packet": sum(not r["packets"] for r in rows),
              "no_finite_reference": sum(r["truth_dbm"] is None for r in rows),
              "guarded": sum(r["predictions"]["unknown_guard"] < r["predictions"]["local_map"] for r in rows)}
    scored = [r for r in rows if r["truth_dbm"] is not None and r["packets"]]
    truth = np.array([r["truth_dbm"] for r in scored])
    weak = truth < WEAK_DBM
    result.update(n=len(scored), weak=int(weak.sum()), strong=int((~weak).sum()), methods={})
    if not scored:
        return result
    for method in METHODS:
        estimated = np.array([r["predictions"][method] for r in scored])
        error = abs(estimated - truth)
        safe = estimated >= WEAK_DBM
        result["methods"][method] = {"within_3": int((error <= 3).sum()),
                                     "within_5": int((error <= 5).sum()), "mae_db": float(error.mean()),
                                     "weak_as_safe": int((weak & safe).sum()),
                                     "safe_as_weak": int((~weak & ~safe).sum())}
    return result


def earliest_by_position(rows):
    unique = {}
    for row in rows:
        unique.setdefault((row["case"], tuple(row["xyz"])), row)
    return list(unique.values())


def report(rows):
    return {"all": summarize(rows), "first_per_task_position": summarize(earliest_by_position(rows)),
            "per_scene": {scene: summarize([r for r in rows if r["scene"] == scene])
                          for scene in sorted({r["scene"] for r in rows})}}


def development(batch, output):
    summary_path = batch / "score01/summary.json"
    frozen = verified_json(summary_path, SUMMARY_SHA)
    rows, task_count, score_hashes = [], 0, {}
    for scene in frozen["per_scene"]:
        sources, source_hashes = scene_inputs(scene)
        score_path = batch / f"score01/{scene}.json"
        scores = read(score_path)
        labels = verified_json(batch / f"labels01/{scene}/labels.json", frozen["labels_by_scene"][scene])
        if scores["commit"] != frozen["commit"] or scores["input_hashes"] != source_hashes:
            raise ValueError("Original scores do not match the frozen receipt")
        by_case = {task["case"]: task for task in scores["cases"]}
        score_hashes[scene] = digest(score_path)
        for spec, observation, receipt, decisions in sources:
            case = spec["case"]
            task_count += 1
            floor = labels["floors"][spec["floor"]]
            archived = by_case[case]["rows"]
            if not decisions:
                if archived or receipt["maps"]:
                    raise ValueError("Original source has inconsistent empty task")
                continue
            maps = OBSTRUCTION / f"capture01/{case}.map.jsonl.gz"
            if digest(maps) != receipt["sha256"]:
                raise ValueError("Observed map changed")
            labels_by_xyz = {tuple(point["xyz"]): point["clean_dbm"] for point in floor["labels"]}
            inputs = [(step, [{"xyz": xyz, "truth_dbm": labels_by_xyz[xyz]} for xyz, _ in options])
                      for step, options in decisions]
            new = prediction_rows(case, scene, floor, inputs, observation["samples"], maps)
            for generated, original in zip(new, archived, strict=True):
                if (any(generated[key] != original[key] for key in ("step", "ordinal", "packets"))
                        or list(generated["xyz"]) != original["xyz"]
                        or generated["truth_dbm"] != original["truth_csi_dbm"]
                        or not np.allclose([generated["predictions"][m] for m in METHODS[:2]],
                                           [original["predictions"][m] for m in ("packet_rssi", "packet_rssi_local")],
                                           atol=1e-9, rtol=0)):
                    raise ValueError("Replay failed to reproduce the scored baseline")
            rows.extend(new)
    if task_count != EXPECTED_TASKS or len(rows) != EXPECTED_CANDIDATES:
        raise ValueError("Candidate cohort changed")
    write(output, {"source_commit": commit(), "script_sha256": digest(Path(__file__)),
                   "manifest_sha256": frozen["manifest_sha256"], "score_summary_sha256": SUMMARY_SHA,
                   "scene_score_sha256": score_hashes, "rules": {"unknown_cutoff": UNKNOWN_CUTOFF},
                   "task_count": task_count, "scores": report(rows), "rows": rows})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    development(args.batch, args.output)
