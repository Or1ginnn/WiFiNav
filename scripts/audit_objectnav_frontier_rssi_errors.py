#!/usr/bin/env python3
"""Explain fixed-cohort RSSI errors without changing the predictor or navigation."""
import argparse
import json
import math
from pathlib import Path
from collections import defaultdict

import numpy as np

from audit_objectnav_ap_reproduction import StructuralRays
from audit_objectnav_frontier_prediction import (
    SCENES, SOURCE, THRESHOLD_DBM, commit, digest, replay, verified_json, write,
)
from objectnav_frontier_rssi import DISTANCE_SCALE_M, NEIGHBORS

SOURCE_COMMIT = "a084b7dbfab2c694b84d96383c843306864c020b"
PREDICTIONS_SHA256 = "52721b2fad8cf4b5b7e3aa0f5ed1c05a75344cc3bca1aa6d4ffa531ca089cd73"
MANIFEST_SHA256 = "cd395498bbb47b195f9c74e980e64e1ad150838966e3b3aa04f1fda28202bfa5"
TRAJECTORIES_SHA256 = "20668e9f88f643972a786acaf1be7c825c37297449134cb007fa7cb727eadb04"
INPUTS_SHA256 = dict(zip(SCENES, (
    "af4937748e4fb931cce8d0e368792a68d45fc97b7c2de85f2114d16a3d178b44",
    "23b8364876a2340a7610ab4953c8a7b1a4e1582cdd2ca5e192dcd47372252066",
    "2b8277f3c9d10b13fe3ae3f6d60eb7c1fa4b5da69bc55760dd6a1544f577ef7c",
    "bee59f3f422e92625e1d8338130dc366e81ad5f6602f3399959e6982e4e24fc1",
)))
EXAMPLE = ("qk9eeNeR4vw.1336", 422, 2)


def inputs(source, scene):
    return source / f"{scene}.inputs.json"


def predictions(source):
    result = verified_json(source / "summary.json", PREDICTIONS_SHA256)
    if result["execution_commit"] != SOURCE_COMMIT or result["threshold_dbm"] != THRESHOLD_DBM:
        raise ValueError("Unexpected original prediction settings")
    return result


def radio_parameters(manifest, task):
    case = task["case"]
    geometry = verified_json(SOURCE / case / "geometry.json", manifest["cases"][case]["geometry_sha256"])
    ap, = geometry["floors"][task["floor"]]["candidates"]
    return geometry, ap["xyz"]


def trace_radio(manifest, tasks, traces):
    geometry, anchor = radio_parameters(manifest, tasks[0])
    rays = StructuralRays(geometry)
    receiver_positions = {}
    for task in tasks:
        other, ap = radio_parameters(manifest, task)
        if other["config"] != geometry["config"] or ap != anchor:
            raise ValueError("Scene radio configuration changed across tasks")
        receiver_positions.update(dict.fromkeys(map(tuple, traces[task["case"]][:len(task["samples_dbm"])])))
        for decision in task["decisions"]:
            for c in decision["candidates"]:
                x, z = c["frontier_xz"]
                ep = tuple(c["endpoint_xyz"])
                receiver_positions[ep] = None
                receiver_positions[(x, ep[1], z)] = None
    distance, hits = rays.links(anchor, list(receiver_positions))
    cfg = geometry["config"]
    free = cfg["reference_rss_1m_dbm"] - 20 * np.log10(np.maximum(distance, 1.))
    losses = cfg["loss_db_per_crossing"]
    for xyz, d, strength, groups in zip(receiver_positions, distance, free, hits):
        loss = sum(max(losses[k] for k in labels) for _, labels in groups)
        receiver_positions[xyz] = {
            "distance_m": float(d), "unobstructed_dbm": float(strength), "structure_loss_db": loss,
            "dbm": float(np.round(strength - loss, 2)),
            "crossings": [{"distance_from_ap_m": float(s), "labels": sorted(labels),
                           "loss_db": max(losses[k] for k in labels)} for s, labels in groups],
        }
    return anchor, receiver_positions


def checked_pairs(staged, forecasts):
    if len(staged) != len(forecasts):
        raise ValueError("Candidate cohort size changed")
    for expected, row in zip(staged, forecasts):
        if any(row[k] != v for k, v in expected.items()):
            raise ValueError("Candidate coordinate or frozen label changed")
        yield row


def task_errors(task, forecast, trace, radio, anchor):
    samples = task["samples_dbm"]
    coords = list(map(tuple, trace[:len(samples)]))
    if [radio[p]["dbm"] for p in coords] != samples:
        raise ValueError(f"Historical RSSI drift at {task['case']}")
    prefix = {}
    records = []
    example = None
    cursor = 0
    if len(task["decisions"]) != len(forecast["decisions"]):
        raise ValueError("Decision count changed")
    for prior, decision in zip(task["decisions"], forecast["decisions"]):
        step = decision["step"]
        if step != prior["step"]:
            raise ValueError("Decision step changed")
        for i in range(cursor, step + 1):
            x, _, z = coords[i]
            prefix.setdefault((math.floor(x/.25), math.floor(z/.25)), i)
        cursor = step + 1
        if len(prefix) != decision["observed_cells"]:
            raise ValueError("Historical observation count changed")
        indices = np.array(list(prefix.values()))
        positions = np.array([coords[i] for i in indices])[:, [0, 2]]
        prior_min = min(samples[i] for i in prefix.values())
        raw_min = min(samples[:step + 1])
        for ordinal, c in enumerate(checked_pairs(prior["candidates"], decision["candidates"]), 1):
            target = c["frontier_xz"]
            distance = np.linalg.norm(positions - target, axis=1)
            order = np.argsort(distance, kind="stable")[:NEIGHBORS]
            nearest = indices[order]
            spread = distance[order]
            weights = np.exp(-(spread - spread.min()) / DISTANCE_SCALE_M)
            readings = [samples[i] for i in nearest]
            if (len(nearest) != c["support_cells"] or abs(spread.min()-c["nearest_measurement_m"]) > 1e-9
                    or abs(np.average(readings, weights=weights)-c["history_dbm"]) > 1e-9):
                raise ValueError("History support differs from the frozen run")
            physical = [radio[coords[i]] for i in nearest]
            xyz = tuple(c["endpoint_xyz"])
            truth = radio[xyz]
            if truth["dbm"] != c["truth_dbm"]:
                raise ValueError("Simulated endpoint value changed")
            if not min(readings)-1e-9 <= c["local_map_dbm"] <= max(readings)+1e-9:
                raise ValueError("Local-map estimate outside its source readings")
            distance_gap = float(np.average([p["unobstructed_dbm"] for p in physical], weights=weights)
                                 - truth["unobstructed_dbm"])
            material_gap = float(truth["structure_loss_db"]
                                 - np.average([p["structure_loss_db"] for p in physical], weights=weights))
            if abs(distance_gap + material_gap - (c["history_dbm"] - c["truth_dbm"])) > .01001:
                raise ValueError("Propagation ledger does not reconcile")
            raw = radio[(target[0], xyz[1], target[1])]
            identity = (task["case"], step, ordinal)
            record = {**c, "case": task["case"], "scene": task["scene"], "step": step, "ordinal": ordinal,
                      "history_min_dbm": prior_min, "raw_history_min_dbm": raw_min,
                      "support_min_dbm": min(readings), "support_max_dbm": max(readings),
                      "current_dbm": samples[step], "endpoint_structure_loss_db": truth["structure_loss_db"],
                      "distance_gap_db": distance_gap, "material_gap_db": material_gap,
                      "unsnapped_truth_dbm": raw["dbm"]}
            records.append(record)
            if identity == EXAMPLE:
                example = {"row": record, "ap_xyz": anchor, "radio": truth, "unsnapped_radio": raw,
                           "current_xyz": coords[step], "current_radio": radio[coords[step]], "support": [
                    {"step": int(i), "xyz": coords[i], "history_weight": float(w / weights.sum()), **p}
                    for i, w, p in zip(nearest, weights, physical)
                ]}
    return records, example


def audit_scene(source, scene, output):
    frozen = predictions(source)
    manifest = verified_json(SOURCE / "manifest.json", MANIFEST_SHA256)
    archived = verified_json(SOURCE / "results.json", TRAJECTORIES_SHA256)
    traces = {t["case"]: t["trace"]["positions"] for t in archived if t["track"] == "no_signal"}
    prepared = verified_json(inputs(source, scene), INPUTS_SHA256[scene])
    mapped = {t["case"]: t for t in frozen["tasks"] if t["scene"] == scene}
    floors = defaultdict(list)
    for task in prepared["tasks"]:
        floors[task["floor"]].append(task)
    records, example = [], None
    for tasks in floors.values():
        anchor, radio = trace_radio(manifest, tasks, traces)
        for task in tasks:
            task_rows, case_example = task_errors(task, mapped.pop(task["case"]), traces[task["case"]], radio, anchor)
            records.extend(task_rows)
            example = case_example or example
    if mapped or len(records) != frozen["per_scene"][scene]["points"]:
        raise ValueError("Scene cohort changed")
    write(output, {"scene": scene, "execution_commit": commit(), "input_sha256": INPUTS_SHA256[scene],
                   "predictions_sha256": PREDICTIONS_SHA256, "records": records, "example": example})


def inspect(source, gpu, output):
    case, step, _ = EXAMPLE
    scene = case.split(".")[0]
    replay(inputs(source, scene), output, gpu, inspection={
        "execution_commit": SOURCE_COMMIT, "dataset_sha256": INPUTS_SHA256[scene], "case": case, "step": step,
    })


def diagnostics(rows):
    t = THRESHOLD_DBM
    weak = [r for r in rows if r["truth_dbm"] < t]
    misses = [r for r in weak if r["local_map_dbm"] >= t]
    return {
        "records": len(rows), "weak": len(weak), "local_misses": len(misses),
        "history_misses": sum(r["history_dbm"] >= t for r in weak),
        "both_missed": sum(r["history_dbm"] >= t for r in misses),
        "all_selected_at_or_above_threshold": sum(r["support_min_dbm"] >= t for r in misses),
        "all_retained_prefix_at_or_above_threshold": sum(r["history_min_dbm"] >= t for r in misses),
        "all_raw_prefix_at_or_above_threshold": sum(r["raw_history_min_dbm"] >= t for r in misses),
        "truth_below_all_selected": sum(r["truth_dbm"] < r["support_min_dbm"] for r in misses),
        "truth_below_all_raw_prefix": sum(r["truth_dbm"] < r["raw_history_min_dbm"] for r in misses),
        "discards_known_weak_from_support": sum(r["support_min_dbm"] >= t > r["history_min_dbm"] for r in misses),
        "with_any_observed_blocked_link": sum(r["observed_blocked_links"] > 0 for r in misses),
        "more_than_half_unknown": sum(r["mean_unknown_fraction"] >= .5 for r in misses),
        "structural_gap_ge_5_db": sum(r["material_gap_db"] >= 5 for r in misses),
        "structural_gap_ge_10_db": sum(r["material_gap_db"] >= 10 for r in misses),
        "structural_gap_gt_distance_gap": sum(r["material_gap_db"] > abs(r["distance_gap_db"]) for r in misses),
        "unsnapped_also_weak": sum(r["unsnapped_truth_dbm"] < t for r in misses),
        "median_structural_gap_db": float(np.median([r["material_gap_db"] for r in misses])) if misses else None,
        "median_distance_gap_db": float(np.median([r["distance_gap_db"] for r in misses])) if misses else None,
    }


def summarize(batch, output):
    scenes = [json.loads((batch / f"{scene}.json").read_bytes()) for scene in SCENES]
    if any(p["execution_commit"] != commit() or p["predictions_sha256"] != PREDICTIONS_SHA256
           or INPUTS_SHA256[p["scene"]] != p["input_sha256"] for p in scenes):
        raise ValueError("Incompatible diagnostic scene")
    rows = [r for p in scenes for r in p["records"]]
    totals = diagnostics(rows)
    if (totals["records"], totals["weak"], totals["local_misses"], totals["history_misses"]) != (5522,1411,953,952):
        raise ValueError("Diagnostic aggregate changed")
    example, = [p["example"] for p in scenes if p["example"]]
    inspected = batch / "map_example.json"
    mapped = json.loads(inspected.read_bytes())
    record, = mapped["tasks"]
    decision, = record["decisions"]
    case, step, ordinal = EXAMPLE
    evidence = decision["candidates"][ordinal-1]
    if mapped["execution_commit"] != commit() or (record["case"], decision["step"]) != (case, step):
        raise ValueError("Unexpected example replay identity")
    if any(evidence[k] != example["row"][k] for k in evidence if k != "support"):
        raise ValueError("Example replays different candidate or scores")
    if len(evidence["support"]) != len(example["support"]):
        raise ValueError("Example support count changed")
    for link, trace in zip(evidence["support"], example["support"]):
        if (link["xz"] != [trace["xyz"][0], trace["xyz"][2]] or link["rssi_dbm"] != trace["dbm"]
                or abs(link["history_weight"] - trace["history_weight"]) > 1e-9):
            raise ValueError("Case replay map support differs from CPU analysis")
        trace.update(link)
    bins = {
        "by_distance": ("nearest_measurement_m", (0., .5, 1.5, 3., float("inf"))),
        "by_unknown": ("mean_unknown_fraction", (0., .25, .5, .75, float("inf"))),
        "by_true_rssi": ("truth_dbm", (float("-inf"), -95., -85., -80., -75., float("inf"))),
    }
    write(output, {"execution_commit": commit(), "predictions_sha256": PREDICTIONS_SHA256,
                   "map_example_sha256": digest(inspected), "totals": totals, "example": example,
                   "per_scene": {p["scene"]: diagnostics(p["records"]) for p in scenes},
                   "by_observed_obstacle": {str(blocked): diagnostics(
                       [r for r in rows if bool(r["observed_blocked_links"]) == blocked]) for blocked in (False, True)},
                   **{name: [{ "interval": [str(lo), str(hi)], **diagnostics([r for r in rows if lo <= r[field] < hi])}
                       for lo, hi in zip(edges, edges[1:])] for name, (field, edges) in bins.items()}})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("scene", "inspect", "summarize"):
        command = sub.add_parser(name)
        command.add_argument("directory", type=Path)
        command.add_argument("output", type=Path)
        if name == "scene":
            command.add_argument("--scene", required=True, choices=SCENES)
        if name == "inspect":
            command.add_argument("--gpu", type=int, default=0)
    args = parser.parse_args()
    if args.action == "scene":
        audit_scene(args.directory, args.scene, args.output)
    elif args.action == "inspect":
        inspect(args.directory, args.gpu, args.output)
    else:
        summarize(args.directory, args.output)


if __name__ == "__main__":
    main()
