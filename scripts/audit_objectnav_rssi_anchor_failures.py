#!/usr/bin/env python3
"""Decompose the archived 100-trajectory RSSI failures on the original decision prefixes."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import gzip
import json
from pathlib import Path
from statistics import mean, median

import numpy as np
from scipy.spatial.distance import cdist

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_ap_reproduction import StructuralRays
from audit_objectnav_frontier_prediction import commit, digest, verified_json, write
from audit_objectnav_rssi_anchor_proxy import supported_downward
from audit_objectnav_rssi_unknown_map import step_predictions
from audit_objectnav_rssi_unknown_scale import scene_cases
from objectnav_known_ap_csi import WEAK_DBM, path_loss

MANIFEST_SHA = "8d73cd70a6b346e0fbe69f9a6fbd6b10df99acb5d4a05f69253c3f9b5915524e"
SUMMARY_SHA = "d5cacfbd8656480e2aeadd31f6eeaecf53a405b906bd93aca3f4ece2f34c2da5"
SCORE_COMMIT = "36d5338be2aeff1ba252fbd2314bf754ba4615a6"


def prefix_details(local, ap, height, targets, positions, readings, target_crossings, past_crossings):
    """Only the evidence fields use full-scene crossings. Estimates use the observed prefix."""
    predictions, unknown = step_predictions(local, ap, height, positions, readings, targets)
    distances = cdist(targets, positions)
    target_loss = path_loss(ap, targets, height)
    transported = (readings + path_loss(ap, positions, height))[None, :] - target_loss[:, None]
    weights = np.exp(-distances / 1.5)
    weights /= weights.sum(axis=1, keepdims=True)
    bridge_hits, bridge_unknown = local.trace(targets, positions)
    nearest = np.argmin(distances, axis=1)
    details = []
    for i, j in enumerate(nearest):
        prior = float(predictions[2, i])
        anchor = {"distance_dbm": prior, "nearest_dbm": float(transported[i, j]),
                  "nearest_m": float(distances[i, j]), "nearest_bridge_hits": int(bridge_hits[i, j]),
                  "nearest_bridge_unknown_m": float(bridge_unknown[i, j])}
        same = past_crossings == target_crossings[i]
        details.append({
            "history": float(predictions[0, i]), "local_map": float(predictions[1, i]), "unknown_guard": prior,
            "supported_downward": supported_downward(anchor),
            "target_ap_unknown_fraction": float(unknown[i]),
            "nearest": anchor, "same_crossing_count_anchors": int(same.sum()),
            "true_target_crossings": int(target_crossings[i]),
            "true_nearest_crossings": int(past_crossings[j]),
            "clear_history_weight": float(weights[i, past_crossings == 0].sum()),
            "less_blocked_history_weight": float(weights[i, past_crossings < target_crossings[i]].sum()),
            "incorrectly_strong_anchor_weight": float(weights[i, transported[i] >= WEAK_DBM].sum()),
        })
    return details


def run_scene(batch, output, scene):
    manifest = verified_json(batch / "manifest.json", MANIFEST_SHA)
    capture_dir = batch / f"{scene}.capture"
    radio = batch / f"{scene}.radio/scores.json"
    scores = json.loads(radio.read_bytes())
    capture_path = capture_dir / "capture.json"
    capture = verified_json(capture_path, scores["capture_sha256"])
    if (capture["manifest_sha256"] != MANIFEST_SHA or scores["commit"] != SCORE_COMMIT
            or capture["commit"] != SCORE_COMMIT or manifest["commit"] != SCORE_COMMIT):
        raise ValueError("Unrecognized 100-trajectory archive")
    case_rows = defaultdict(lambda: defaultdict(list))
    for row in scores["rows"]:
        case_rows[row["case"]][row["step"]].append(row)
    findings = []
    structure = None
    for case, spec, geometry, pose_trace in scene_cases(batch, scene):
        steps = case_rows[case]
        if not steps:
            continue
        if structure is None:
            structure = StructuralRays(geometry)
        floor = geometry["floors"][spec["floor"]]
        ap = np.asarray(floor["candidates"][0]["xyz"])
        config = geometry["config"]
        height = config["ap_height_above_floor_m"] - config["rx_height_above_floor_m"]
        history = [row for row in scores["attempts"][case] if row["received"]]
        received_steps = [p["step"] for p in history]
        if received_steps != sorted(set(received_steps)) or any(
                np.linalg.norm(np.asarray(p["position_xyz"]) - pose_trace["positions"][p["step"]]) > 1.e-6
                for p in history):
            raise ValueError("Historical packets changed")
        samples = np.array([p["position_xyz"] for p in history]).reshape(-1, 3)
        readings = np.array([p["rssi_dbm"] for p in history])
        path = capture_dir / f"{case}.map.jsonl.gz"
        if digest(path) != capture["cases"][case]["map_sha256"]:
            raise ValueError("Observed map changed")
        candidates = sorted({tuple(r["xyz"]) for group in steps.values() for r in group})
        _, rays = structure.links(ap[None], np.concatenate((samples, np.asarray(candidates))))
        counts = np.array([len(ray) for ray in rays])
        target_by_pos = dict(zip(candidates, counts[len(history):], strict=True))
        with gzip.open(path, "rt") as stream:
            for raw in stream:
                step, snapshot = json.loads(raw)
                group = steps.pop(step, [])
                if not group:
                    continue
                n = bisect_right(received_steps, step)
                if n != group[0]["packets"]:
                    raise ValueError("Packet count changed")
                if not n:
                    for row in group:
                        findings.append({**row, "case_diagnostics": None})
                    continue
                target_full = np.array([target_by_pos[tuple(r["xyz"])] for r in group])
                details = prefix_details(ObservedMap(snapshot), ap[::2], height, np.asarray(
                    [r["xyz"][::2] for r in group]), samples[:n, ::2], readings[:n], target_full, counts[:n])
                for row, record in zip(group, details, strict=True):
                    if (any(abs(row["predictions"][m] - record[m]) > 1.e-9
                            for m in ("history", "local_map", "unknown_guard"))
                            or (record["true_target_crossings"] > 0) != row["blocked"]):
                        raise ValueError("Physical or prediction archive cannot be reproduced")
                    findings.append({**row, "case_diagnostics": record})
        if steps:
            raise ValueError("Missing original map steps")
    if len(findings) != len(scores["rows"]):
        raise ValueError("Original candidate count changed")
    write(output, {"commit": commit(), "manifest_sha256": MANIFEST_SHA, "scene": scene,
                   "score_sha256": digest(radio), "rows": findings})


def finish(batch, records, output):
    score = verified_json(batch / "summary.json", SUMMARY_SHA)["scores"]["all"]
    manifest = verified_json(batch / "manifest.json", MANIFEST_SHA)
    scenes = sorted({row["scene"] for row in manifest["cases"].values()})
    rows = []
    for scene in scenes:
        result = json.loads((records / f"{scene}.json").read_bytes())
        if (result["score_sha256"] != digest(batch / f"{scene}.radio/scores.json")
                or result["manifest_sha256"] != MANIFEST_SHA or result["commit"] != commit()):
            raise ValueError("Mixed archived input or code revisions")
        rows.extend(r for r in result["rows"] if r["case_diagnostics"] and r["truth_dbm"] is not None)
    weak = [r for r in rows if r["truth_dbm"] < WEAK_DBM]
    misses = [r for r in weak if r["predictions"]["unknown_guard"] >= WEAK_DBM]
    caught = [r for r in weak if r["predictions"]["unknown_guard"] < WEAK_DBM]
    if (len(rows), len(weak), len(misses)) != (score["n"], score["weak"], score["methods"]["unknown_guard"]["weak_as_safe"]):
        raise ValueError("Expected the frozen 657 misses")

    def evidence(sample):
        d = [r["case_diagnostics"] for r in sample]
        unknown = [v["target_ap_unknown_fraction"] >= .5 for v in d]
        mixed = [v["less_blocked_history_weight"] > .5 for v in d]
        return {"count": len(sample), "at_least_half_ray_unknown": sum(unknown),
                "majority_weight_from_less_blocked_anchors": sum(mixed),
                "both_conditions": sum(a and b for a, b in zip(unknown, mixed, strict=True)),
                "nearest_under_threshold": sum(v["nearest"]["nearest_dbm"] < WEAK_DBM for v in d),
                "same_full_crossing_count_absent": sum(v["same_crossing_count_anchors"] == 0 for v in d),
                "median_nearest_range_m": median(v["nearest"]["nearest_m"] for v in d),
                "median_less_blocked_weight": median(v["less_blocked_history_weight"] for v in d)}

    measures = {}
    for method in ("history", "unknown_guard", "supported_downward"):
        truth = np.array([r["truth_dbm"] for r in rows])
        value = np.array([r["case_diagnostics"][method] for r in rows])
        error = abs(value - truth)
        measures[method] = {"weak_as_safe": int(((value >= WEAK_DBM) & (truth < WEAK_DBM)).sum()),
                            "safe_as_weak": int(((value < WEAK_DBM) & (truth >= WEAK_DBM)).sum()),
                            "mae_db": mean(error), "within_3": int((error <= 3.).sum()),
                            "within_5": int((error <= 5.).sum())}
    examples = sorted(misses, key=lambda r: r["predictions"]["unknown_guard"] - r["truth_dbm"], reverse=True)
    write(output, {"commit": commit(), "source_sha256": SUMMARY_SHA, "misses": evidence(misses),
                   "caught": evidence(caught), "metrics": measures, "examples": examples[:5]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scene")
    mode.add_argument("--records", type=Path)
    args = parser.parse_args()
    if args.scene:
        run_scene(args.batch, args.output, args.scene)
    else:
        finish(args.batch, args.records, args.output)
