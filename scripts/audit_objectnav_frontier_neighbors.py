#!/usr/bin/env python3
"""Validate a training-free RSSI predictor using locally compatible historical samples."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_frontier_prediction import ROOT, SCENES, commit, digest, frozen_inputs, verified_json, write
from audit_objectnav_frontier_wall_fit import GEOMETRY_SHA, OBSTRUCTION_PROTOCOL_SHA, SOURCE_PROTOCOL_SHA
from objectnav_frontier_rssi import DISTANCE_SCALE_M, NEIGHBORS
from objectnav_vlfm_rssi import CELL_M, SEVERE_DBM
from run_objectnav_vlfm_rssi_prediction import PINS, distance_loss, observed_prefix

DIAG = ROOT / "runtime/diagnostics"
PROPEM_SHA = "fa3625fd781cafebaafcf6a0489c99c1913e5fc5493f9c7f55cbba6986c0bf71"
RADIUS_M = DISTANCE_SCALE_M
MIN_ANCHORS = 2
ENVELOPE_DB = 3.


def neighbors(cells, targets, ap, observed):
    """Match nearby samples by a measured-clear connector and similar observed AP obstruction."""
    points = np.array([p for p, _ in cells.values()])
    radios = np.array([r for _, r in cells.values()])
    distances = np.linalg.norm(targets[:, None, :] - points[None, :, :], axis=-1)
    corrected = np.broadcast_to(radios, distances.shape)
    compatible = distances <= RADIUS_M
    if ap is not None:
        corrected = radios + distance_loss(ap, points) - distance_loss(ap, targets)[:, None]
        joined = np.concatenate((targets, points))
        hits, _, occupied = observed.trace(np.asarray([ap]), joined, occupied_length=True)
        count = len(targets)
        compatible &= hits[0, :count, None] == hits[0, None, count:]
        compatible &= np.abs(occupied[0, :count, None] - occupied[0, None, count:]) <= CELL_M + 1e-9
    bridges, unknown = observed.trace(targets, points)
    compatible &= (bridges == 0) & (unknown <= CELL_M + 1e-9)
    ordered = np.argsort(distances, axis=1, kind="stable")
    results = []
    for row, order in enumerate(ordered):
        values, d = corrected[row], distances[row]
        base = order[:NEIGHBORS]
        near = order[d[order] <= RADIUS_M][:NEIGHBORS]
        same = order[compatible[row, order]][:NEIGHBORS]

        def estimate(ids):
            weights = np.exp(-(d[ids] - d[ids[0]]) / DISTANCE_SCALE_M)
            return float(np.average(values[ids], weights=weights))

        prediction = {
            "estimated_ap": estimate(base),
            "near": estimate(near) if len(near) >= MIN_ANCHORS else None,
            "matched": estimate(same) if len(same) >= MIN_ANCHORS else None,
            "near_count": len(near), "matched_count": len(same),
            "near_min_m": float(d[near[0]]) if len(near) else None,
            "matched_min_m": float(d[same[0]]) if len(same) else None,
            "min_dbm": None, "max_dbm": None, "guarded": None,
        }
        if len(same) >= MIN_ANCHORS:
            low, high = float(values[same].min()), float(values[same].max())
            prediction.update(min_dbm=low, max_dbm=high)
            if high + ENVELOPE_DB < SEVERE_DBM or low - ENVELOPE_DB >= SEVERE_DBM:
                prediction["guarded"] = prediction["matched"]
        results.append(prediction)
    return results


def replay(task, source, trace, capture, receipt, refs):
    decisions = task["decisions"]
    assert [d["step"] for d in decisions] == [d["step"] for d in source["decisions"]]
    if not decisions:
        assert receipt["maps"] == 0
        return []
    path = capture / f"{task['case']}.map.jsonl.gz"
    assert len(decisions) == receipt["maps"] and digest(path) == receipt["sha256"]
    positions = np.asarray(trace["trace"]["positions"])
    cells, cursor, rows = {}, 0, []
    with gzip.open(path, "rt") as maps:
        for decision in decisions:
            step, snapshot = json.loads(next(maps))
            assert step == decision["step"]
            ap = decision["ap"]
            assert ap["source_step"] is None or ap["source_step"] <= step
            cursor = observed_prefix(positions, source["samples_dbm"], cursor, step, cells)
            assert len(cells) == decision["observed_cells"]
            candidates = decision["candidates"]
            predictions = neighbors(cells, np.array([r["endpoint_xz"] for r in candidates]),
                                    ap["point_xz"], ObservedMap(snapshot))
            for candidate, pred in zip(candidates, predictions):
                ordinal = candidate["ordinal"]
                ref = refs.pop((task["case"], step, ordinal))
                x, z = candidate["endpoint_xz"]
                truth = candidate["truth"]["endpoint_dbm"]
                assert [x, z, truth] == [float(ref[n]) for n in ("endpoint_x", "endpoint_z", "truth_dbm")]
                assert math.isclose(pred["estimated_ap"], float(ref["estimated_ap"]), abs_tol=1e-9, rel_tol=0.)
                rows.append({"scene": task["scene"], "case": task["case"], "step": step,
                             "candidate": ordinal, "x": x, "z": z, "ap_status": ap["status"],
                             "truth_dbm": truth, "propem": float(ref["visibility_shadow_unknown"]), **pred,
                             "matched_with_fallback": pred["estimated_ap"] if pred["matched"] is None else pred["matched"]})
        assert not maps.readline()
    return rows


def measure(rows, method):
    covered = [r for r in rows if r[method] is not None]
    truth = np.array([r["truth_dbm"] for r in covered])
    errs = np.array([r[method] for r in covered]) - truth
    weak = truth < SEVERE_DBM
    safe = np.array([r[method] >= SEVERE_DBM for r in covered], dtype=bool)
    weak_held = sum(r["truth_dbm"] < SEVERE_DBM for r in rows) - int(weak.sum())
    return {
        "total": len(rows), "covered": len(covered),
        "weak_covered": int(weak.sum()), "weak_held": weak_held,
        "safe_held": len(rows) - len(covered) - weak_held,
        "mae_db": float(np.abs(errs).mean()) if covered else None,
        "p90_db": float(np.quantile(np.abs(errs), .9)) if covered else None,
        "false_safe": int(np.count_nonzero(weak & safe)),
        "false_weak": int(np.count_nonzero(~weak & ~safe)),
        "safe_calls": int(safe.sum()),
    }


def summarize(rows):
    methods = ("estimated_ap", "propem", "matched_with_fallback", "near", "matched", "guarded")
    results = {name: measure(rows, name) for name in methods}
    for name in ("near", "matched", "guarded"):
        subset = [r for r in rows if r[name] is not None]
        results[f"{name}_same_points"] = {control: measure(subset, control) for control in ("estimated_ap", "propem")}
        # Compare the same scene-level count against ranking by distance from the RSSI threshold.
        ranked = []
        for scene in SCENES:
            scene_rows = [r for r in rows if r["scene"] == scene]
            count = sum(r[name] is not None for r in scene_rows)
            ranked.extend(sorted(scene_rows, key=lambda r: -abs(r["estimated_ap"] - SEVERE_DBM))[:count])
        results[f"{name}_same_coverage_margin"] = measure(ranked, "estimated_ap")
    shared = [r for r in rows if r["matched"] is not None]
    results["matched_same_points"]["near"] = measure(shared, "near")
    return results


def run(output):
    previous = DIAG / "objectnav_frontier_obstruction_20261204"
    capture = previous / "capture01"
    parent = verified_json(previous / "attempt01/protocol.json", OBSTRUCTION_PROTOCOL_SHA)
    csi_path = DIAG / "objectnav_csi_frontier20_20261202/attempt01/protocol.json"
    csi = verified_json(csi_path, SOURCE_PROTOCOL_SHA)
    receipts = verified_json(capture / "receipt.json", parent["capture_receipt_sha256"])
    receipts = {r["case"]: r for r in receipts["tasks"]}
    assert sorted(receipts) == csi["cases"] and parent["parent"] == SOURCE_PROTOCOL_SHA
    propem_path = DIAG / "objectnav_frontier_propem_20261204/attempt01/frontiers.csv"
    assert digest(propem_path) == PROPEM_SHA
    with propem_path.open(encoding="utf-8-sig") as file:
        refs = {(r["case"], int(r["step"]), int(r["candidate"])): r for r in csv.DictReader(file)}
    assert len(refs) == 4719
    _, traces, _ = frozen_inputs()
    output.mkdir()
    write(output / "protocol.json", {
        "execution_commit": commit(), "script_sha256": digest(Path(__file__)),
        "obstruction_protocol_sha256": OBSTRUCTION_PROTOCOL_SHA, "csi_protocol_sha256": SOURCE_PROTOCOL_SHA,
        "propem_csv_sha256": PROPEM_SHA, "source_manifest_sha256": PINS["manifest.json"],
        "source_results_sha256": PINS["results.json"], "vlfm_revision": csi["model_revision"],
        "profile_sha256": csi["profile_sha256"], "cases": csi["cases"], "radius_m": RADIUS_M,
        "bridge_unknown_max_m": CELL_M, "occupied_length_difference_max_m": CELL_M, "min_anchors": MIN_ANCHORS,
        "severe_dbm": SEVERE_DBM, "envelope_buffer_db": ENVELOPE_DB,
        "gate": "Compare MAE and weak misses on identical points and measure false-safe counts at equal coverage.",
    })
    results, cases = [], []
    for scene in sorted(SCENES):
        source = DIAG / "objectnav_frontier_rssi_compare_20261201" / f"{scene}.inputs.json"
        prepared = {r["case"]: r for r in verified_json(source, csi["prepared_sha256"][scene])["tasks"]}
        geometry = verified_json(previous / f"attempt01/{scene}.json", GEOMETRY_SHA[scene])
        for task in geometry["cases"]:
            case = task["case"]
            results.extend(replay(task, prepared[case], traces[case], capture, receipts[case], refs))
            cases.append(case)
    assert sorted(cases) == csi["cases"] and not refs
    groups = {"all": results, "through_25": [r for r in results if r["step"] <= 25],
              **{s: [r for r in results if r["scene"] == s] for s in sorted(SCENES)}}
    summary = {name: summarize(rows) for name, rows in groups.items()}
    assert summary["all"]["estimated_ap"]["false_safe"] == 782
    write(output / "summary.json", summary)
    with (output / "frontiers.csv").open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print(json.dumps({n: summary[n] for n in ("all", "through_25")}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
