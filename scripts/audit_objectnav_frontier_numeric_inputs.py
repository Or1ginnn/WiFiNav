#!/usr/bin/env python3
"""Export the same causal RSSI features on development and disjoint archive scenes."""
import argparse
from bisect import bisect_right
import csv
import gzip
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
import os
from pathlib import Path
import pickle
import subprocess

import numpy as np
from scipy.spatial.distance import cdist

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_ap_random20 import METADATA_SHA, SOURCE as MEDIUM, source_traces
from audit_objectnav_frontier_neighbors import PROPEM_SHA, neighbors
from audit_objectnav_frontier_prediction import ROOT, SCENES, commit, digest, frozen_inputs, verified_json, write
from audit_objectnav_frontier_propem import forecasts
from audit_objectnav_frontier_risk_transfer import (
    ARCHIVES, CASES, CAUSAL_SHA, CSI_ROOT, OBSERVATIONS, ap_prefix,
)
from audit_objectnav_frontier_wall_fit import GEOMETRY_SHA, OBSTRUCTION_PROTOCOL_SHA, SOURCE_PROTOCOL_SHA
from audit_objectnav_receiver_v2 import COHORTS
from objectnav_floor_protocol import load_scene
from objectnav_frontier_rssi import DISTANCE_SCALE_M
from objectnav_rssi_sensor import PointRSSI
from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE
from run_objectnav_sim_compare import scene_inputs
from run_objectnav_vlfm_rssi_pilot import radio_env
from run_objectnav_vlfm_rssi_prediction import distance_loss, observed_prefix

DIAG = ROOT / "runtime/diagnostics"
OBSTRUCTION = DIAG / "objectnav_frontier_obstruction_20261204"
CAPTURE_SHA = "e912902c95f1b684df86753c3612ba015d165c769b78c6c5afcaef30629736f4"
TRANSFER_SHA = "dcf6ce46e8abae5248fd40a317c092de3da7bbc8a0351dc87f09a745b54f80d7"
TOLERANCE = 3.
PRIOR_REFERENCE_DBM = -48.
PRIOR_WALL_DB = 8.
ANCHORS = 24
GP_NOISE = .25


def read_csv(path, expected):
    assert digest(path) == expected
    with path.open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def interval_mode(values, weights):
    """Center the length-six-dB interval with the most reference weight."""
    order = np.argsort(values, kind="stable")
    values, weights = values[order], weights[order]
    right = np.searchsorted(values, values + 2 * TOLERANCE, side="right")
    mass = np.r_[0., np.cumsum(weights)]
    best = int(np.argmax(mass[right] - mass[:-1]))
    stop = right[best]
    center = np.average(values[best:stop], weights=weights[best:stop])
    return float(np.clip(center, values[stop - 1] - TOLERANCE, values[best] + TOLERANCE))


def numeric_features(cells, points, ap, observed, robot):
    """Every element is derived solely from the decision prefix."""
    past = np.array([p for p, _ in cells.values()])
    rssi = np.array([r for _, r in cells.values()])
    merged = np.concatenate((points, past))
    count = len(points)
    loss = distance_loss(ap, merged)
    hits, unknown, occupied = (v[0] for v in observed.trace(np.asarray([ap]), merged, occupied_length=True))
    bridge_hits, bridge_unknown = observed.trace(points, past)
    geometry = np.column_stack((merged / DISTANCE_SCALE_M, hits, occupied / .5, unknown / 3.))
    separation = cdist(geometry[:count], geometry[count:])
    distances = cdist(points, past)
    baselines, _ = forecasts(cells, points, ap, observed)
    matched = neighbors(cells, points, ap, observed)
    result = []
    for i, point in enumerate(points):
        ids = np.argsort(separation[i], kind="stable")[:ANCHORS]
        nearest = int(distances[i].argmin())
        normalized = rssi + loss[count:]
        anchor_values = normalized[ids] - loss[i]
        weight = np.exp(-(separation[i, ids] - separation[i, ids[0]]))
        kernel = np.exp(-cdist(geometry[count + ids], geometry[count + ids]))
        mean = np.average(normalized[ids], weights=weight)
        gp = mean + np.exp(-separation[i, ids]) @ np.linalg.solve(
            kernel + GP_NOISE * np.eye(len(ids)), normalized[ids] - mean) - loss[i]
        baseline = float(baselines["estimated_ap"][i])
        result.append({
            "distance_dbm": baseline,
            "propem_dbm": float(baselines["visibility_shadow_unknown"][i]),
            "nearest_dbm": float(normalized[nearest] - loss[i]),
            "modal_dbm": interval_mode(anchor_values, weight),
            "gp_dbm": float(gp),
            "ray_dbm": float(PRIOR_REFERENCE_DBM - loss[i] - PRIOR_WALL_DB * hits[i]),
            "matched_dbm": baseline if matched[i]["matched"] is None else matched[i]["matched"],
            "anchor_spread": float(np.sqrt(np.average((normalized[ids] - mean) ** 2, weights=weight))),
            "nearest_m": float(distances[i, nearest]),
            "nearest_bridge_hits": int(bridge_hits[i, nearest]),
            "nearest_bridge_unknown_m": float(bridge_unknown[i, nearest]),
            "matched_count": matched[i]["matched_count"],
            "observed_hits": int(hits[i]), "unknown_m": float(unknown[i]), "occupied_m": float(occupied[i]),
            "ap_distance_m": float(np.linalg.norm(point - ap)),
            "robot_distance_m": float(np.linalg.norm(point - robot)),
        })
    return result


def extract(case, decisions, positions, readings, maps_path, receipt, references, feature_fn=numeric_features):
    if not decisions:
        assert receipt["maps"] == 0
        return []
    assert digest(maps_path) == receipt["sha256"] and len(decisions) == receipt["maps"]
    cells, cursor, output = {}, 0, []
    with gzip.open(maps_path, "rt") as maps:
        for decision in decisions:
            step, snapshot = json.loads(next(maps))
            assert step == decision["step"]
            cursor = observed_prefix(positions, readings, cursor, step, cells)
            ap = decision["ap"]
            assert ap["source_step"] is None or ap["source_step"] <= step
            candidates = decision["candidates"]
            if ap["point_xz"] is None:
                continue
            points = np.array([row["endpoint_xz"] for row in candidates])
            estimates = feature_fn(cells, points, ap["point_xz"], ObservedMap(snapshot), positions[step, [0, 2]])
            for row, values in zip(candidates, estimates):
                key = case, step, row["ordinal"]
                ref = references.pop(key)
                assert math.isclose(values["distance_dbm"], float(ref["estimated_ap"]), abs_tol=1e-9, rel_tol=0.)
                if "visibility_shadow_unknown" in ref:
                    assert math.isclose(values["propem_dbm"], float(ref["visibility_shadow_unknown"]), abs_tol=1e-9)
                output.append({"case": case, "scene": case.split(".")[0], "step": step, "candidate": row["ordinal"],
                               "x": row["endpoint_xz"][0], "z": row["endpoint_xz"][1],
                               "truth_dbm": row["truth_dbm"], **values})
        assert not maps.readline()
    return output


def development(feature_fn=numeric_features):
    csi = verified_json(DIAG / "objectnav_csi_frontier20_20261202/attempt01/protocol.json", SOURCE_PROTOCOL_SHA)
    parent = verified_json(OBSTRUCTION / "attempt01/protocol.json", OBSTRUCTION_PROTOCOL_SHA)
    capture = OBSTRUCTION / "capture01"
    tasks = verified_json(capture / "receipt.json", parent["capture_receipt_sha256"])["tasks"]
    receipt = {r["case"]: r for r in tasks}
    source = DIAG / "objectnav_frontier_propem_20261204/attempt01/frontiers.csv"
    references = {(r["case"], int(r["step"]), int(r["candidate"])): r for r in read_csv(source, PROPEM_SHA)
                  if r["ap_status"] != "unavailable"}
    assert len(references) == 4275
    _, traces, _ = frozen_inputs()
    rows = []
    for scene in sorted(SCENES):
        path = DIAG / "objectnav_frontier_rssi_compare_20261201" / f"{scene}.inputs.json"
        prepared = {r["case"]: r for r in verified_json(path, csi["prepared_sha256"][scene])["tasks"]}
        for task in verified_json(OBSTRUCTION / f"attempt01/{scene}.json", GEOMETRY_SHA[scene])["cases"]:
            case = task["case"]
            decisions = [{**d, "candidates": [
                {**r, "truth_dbm": r["truth"]["endpoint_dbm"]} for r in d["candidates"]
            ]} for d in task["decisions"]]
            rows.extend(extract(case, decisions, np.array(traces[case]["trace"]["positions"]),
                                prepared[case]["samples_dbm"], capture / f"{case}.map.jsonl.gz",
                                receipt[case], references, feature_fn))
    assert len(rows) == 4275 and not references
    return rows, {"input_csv_sha256": PROPEM_SHA, "map_receipt_sha256": parent["capture_receipt_sha256"],
                  "profile_sha256": csi["profile_sha256"], "vlfm_revision": csi["model_revision"], "cases": csi["cases"]}


def capture_module():
    path = OBSTRUCTION / "capture.py"
    assert digest(path) == CAPTURE_SHA
    spec = spec_from_file_location("frozen_depth_capture", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def holdout(output, gpu):
    source = DIAG / "objectnav_frontier_risk_accuracy_20261204/transfer01/frontiers.csv"
    cached = read_csv(source, TRANSFER_SHA)
    assert len(cached) == 1510
    references = {(r["case"], int(r["step"]), int(r["candidate"])): r for r in cached
                  if r["ap_available"] == "True"}
    assert len(references) == 1234
    traces = source_traces()
    manifest_path, manifest_sha = COHORTS["development"]
    manifest = {r["case"]: r for r in verified_json(manifest_path, manifest_sha)["cases"]}
    meta = verified_json(MEDIUM / "metadata.json", METADATA_SHA)
    profile = verified_json(VLFM_APEXNAV_PROFILE, meta["execution_profile_sha256"])
    inputs = {s["scene"]: (p, cfg, s) for p, cfg, s, _ in scene_inputs(meta)}
    causal = {r["case"]: r for r in verified_json(CSI_ROOT / "causal_candidates.json", CAUSAL_SHA)["cases"]
              if r["cohort"] == "development"}
    archived = {}
    for name, (_, result_sha) in ARCHIVES.items():
        path = DIAG / name / "results/results.json"
        archived.update({f"{r['scene']}.{r['trace']['source_row']}": r
                         for r in verified_json(path, result_sha) if r["track"] == "no_signal"
                         if CASES.get(f"{r['scene']}.{r['trace']['source_row']}") == name})
    capture = capture_module()
    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"], "CUDA_VISIBLE_DEVICES": "",
           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    argv = [os.environ["WIFINAV_VLFM_PYTHON"], str(ROOT / "scripts/audit_objectnav_vlfm_maps.py"), "worker"]
    rows, receipts = [], {}
    with subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        for case in sorted(CASES):
            trace = traces[case]["trace"]
            assert trace["positions"] == archived[case]["trace"]["positions"]
            assert trace["actions"] == archived[case]["trace"]["actions"]
            scene = traces[case]["scene"]
            obs = verified_json(OBSERVATIONS / scene / "observations.json", causal[case]["observation_sha256"])
            packets, = [r["samples"] for r in obs["cases"] if r["case"] == case and r["channel"] == "consolidated"]
            assert all(s["position_xyz"] == trace["positions"][s["step"]] for s in packets)
            steps, locations = ap_prefix(causal[case])
            geometry_file = manifest_path.parent / f"{case}.geometry.json"
            geometry = verified_json(geometry_file, manifest[case]["geometry_sha256"])
            mesh = MEDIUM / f"{scene}.navmesh"
            assert digest(mesh) == manifest[case]["mesh_sha256"]
            geometry["navmesh"] = str(mesh.relative_to(ROOT))
            geometry["source_sha256"][geometry["navmesh"]] = manifest[case]["mesh_sha256"]
            path, config, scene_spec = inputs[scene]
            _, episodes, _ = load_scene(path, scene_spec, config, split="train")
            episode = {**episodes["episodes"][traces[case]["source_row"]], "start_position": trace["positions"][0]}
            floor, = geometry["floors"]
            by_step = {}
            for key, step, ordinal in references:
                if key == case:
                    by_step.setdefault(step, []).append(references[(key, step, ordinal)])
            decisions = []
            for step, candidates in sorted(by_step.items()):
                index = bisect_right(steps, step) - 1
                assert index >= 0 and locations[index] is not None
                decisions.append({"step": step, "ap": {"source_step": steps[index], "point_xz": locations[index],
                                                        "status": "available"},
                                  "candidates": [{"ordinal": int(r["candidate"]),
                                                  "endpoint_xz": [float(r["x"]), float(r["z"])],
                                                  "truth_dbm": float(r["truth_dbm"])} for r in candidates]})
            if not decisions:
                receipts[case] = {"maps": 0, "frames": 0}
                continue
            maps = output / f"{case}.map.jsonl.gz"
            frames, drift = capture.capture_map({"case": case, "decisions": decisions},
                                                 (geometry_file, geometry, {}, None, episode), trace, profile, gpu, worker, maps)
            receipts[case] = {"maps": len(decisions), "frames": frames, "pose_drift_m": drift, "sha256": digest(maps)}
            with PointRSSI(RADIO_PYTHON, geometry_file, radio_env()) as radio:
                readings = radio.sample_many(floor, trace["positions"][:frames])
            rows.extend(extract(case, decisions, np.array(trace["positions"][:frames]), readings,
                                maps, receipts[case], references))
            print(case, frames, len(decisions), flush=True)
        pickle.dump(None, worker.stdin, protocol=4)
        worker.stdin.flush()
        if worker.wait() != 0:
            raise RuntimeError("VLFM map worker failed")
    assert len(rows) == 1234 and not references
    return rows, {"input_csv_sha256": TRANSFER_SHA, "trace_archives_sha256": ARCHIVES, "map_receipts": receipts,
                  "capture_sha256": CAPTURE_SHA, "csi_sha256": CAUSAL_SHA,
                  "profile_sha256": meta["execution_profile_sha256"], "vlfm_revision": meta["policy_revision"],
                  "cases": sorted(CASES), "gpu": gpu}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", choices=("development", "holdout"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--gpu", type=int)
    args = parser.parse_args()
    if args.cohort == "holdout" and args.gpu is None:
        parser.error("--gpu is required for holdout depth replay")
    args.output.mkdir()
    rows, source = development() if args.cohort == "development" else holdout(args.output, args.gpu)
    write(args.output / "protocol.json", {"commit": commit(), "script_sha256": digest(Path(__file__)),
                                          "source": source, "count": len(rows), "target_tolerance_db": TOLERANCE})
    with (args.output / "features.csv").open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
