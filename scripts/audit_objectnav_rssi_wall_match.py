#!/usr/bin/env python3
"""Evaluate historical-sample RSSI matching before any navigation integration."""

import argparse
from bisect import bisect_right
import csv
import gzip
import json
import math
import os
from pathlib import Path
import pickle
import subprocess

import numpy as np

from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from objectnav_rssi_wall_match import MATCH_MODES

DIAG = ROOT / "runtime/diagnostics"
BASE_FEATURES = DIAG / "objectnav_frontier_numeric_20261204/development01/features.csv"
BASE_SHA = "8f8bb4e9185594322e9dff31b6f11d3e617c13621315d7a58b07e91da99892af"
DEVELOPMENT_SCENES = frozenset(("GsQBY83r3hb", "U3oQjwTuMX8", "ggNAcMh8JPT", "qk9eeNeR4vw"))
DIAGNOSED_SCENES = frozenset(("4vwGX7U38Ux", "QVAA6zecMHu", "ceJTwFNjqCt", "kJxT5qssH4H"))
HOLDOUT_SCENES = frozenset(("XYyR54sxe6b", "dQrLTxHvLXU"))
HOLDOUT_STEP_STRIDE = 3
HOLDOUT_MAX_FRONTIERS = 3
METHODS = ("legacy", "propem", "same_side", *MATCH_MODES)
KEY = ("case", "scene", "step", "candidate", "x", "z", "truth_dbm")


def extended_features(cells, points, ap, observed, robot):
    from audit_objectnav_frontier_numeric_inputs import numeric_features
    from objectnav_rssi_wall_match import wall_match

    legacy = numeric_features(cells, points, ap, observed, robot)
    estimates = wall_match(cells, points, ap, observed)
    return [before | after for before, after in zip(legacy, estimates)]


def candidates_at(step, snapshot, frames, episode, rule):
    from run_objectnav_vlfm_rssi_diagnostic import MAX_SNAP_M, world_xz
    from run_objectnav_vlfm_rssi_prediction import episode_frame

    origin, angle = episode_frame(episode)
    current = frames[step]
    local_options = [world_xz(xy, origin, angle) for xy in snapshot["frontier_xy"]]
    local_options.sort(key=lambda xy: (math.hypot(xy[0] - current[0], xy[1] - current[2]), *xy))
    options, seen = [], set()
    for x, z in local_options:
        snapped = rule.finder.snap_point(np.array([x, current[1], z], dtype=np.float32))
        if not np.isfinite(snapped).all() or math.hypot(snapped[0] - x, snapped[2] - z) > MAX_SNAP_M:
            continue
        key = tuple(snapped)
        if key in seen:
            continue
        route = rule.shortest(current, [snapped])
        if route is None or not rule.on_floor(route.points):
            continue
        seen.add(key)
        options.append(snapped.tolist())
        if len(options) >= HOLDOUT_MAX_FRONTIERS:
            break
    return options if len(options) >= 2 else []


def fresh_holdout(output, gpu, frozen_path):
    import habitat_sim
    from audit_objectnav_ap_local_map import ObservedMap
    from audit_objectnav_ap_random20 import METADATA_SHA, SOURCE, TRACE_SHA, source_traces
    from audit_objectnav_frontier_numeric_inputs import CAPTURE_SHA, capture_module
    from audit_objectnav_frontier_risk_transfer import CAUSAL_SHA, CSI_ROOT, OBSERVATIONS, ap_prefix
    from audit_objectnav_receiver_v2 import COHORTS
    from objectnav_floor_protocol import SingleFloor, load_scene
    from objectnav_rssi_sensor import PointRSSI
    from run_objectnav_eval import RADIO_PYTHON, VLFM_APEXNAV_PROFILE
    from run_objectnav_sim_compare import scene_inputs
    from run_objectnav_vlfm_rssi_pilot import radio_env
    from run_objectnav_vlfm_rssi_prediction import observed_prefix

    verify_frozen(frozen_path)
    assert not HOLDOUT_SCENES & (DEVELOPMENT_SCENES | DIAGNOSED_SCENES)
    manifest_path, manifest_sha = COHORTS["development"]
    manifest = verified_json(manifest_path, manifest_sha)
    cases = [r for r in manifest["cases"] if r["scene"] in HOLDOUT_SCENES]
    assert {r["scene"] for r in cases} == HOLDOUT_SCENES and len(cases) == 4
    meta = verified_json(SOURCE / "metadata.json", METADATA_SHA)
    profile = verified_json(VLFM_APEXNAV_PROFILE, meta["execution_profile_sha256"])
    assert meta["split"] == "train" and meta["habitat_sim_version"] == habitat_sim.__version__
    definitions = {s["scene"]: (p, cfg, s) for p, cfg, s, _ in scene_inputs(meta)}
    causal = {r["case"]: r for r in verified_json(CSI_ROOT / "causal_candidates.json", CAUSAL_SHA)["cases"]
              if r["cohort"] == "development"}
    traces = source_traces()
    capture = capture_module()
    rows, receipts = [], {}
    env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"], "CUDA_VISIBLE_DEVICES": "",
           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    argv = [os.environ["WIFINAV_VLFM_PYTHON"], str(ROOT / "scripts/audit_objectnav_vlfm_maps.py"),
            "worker", "--export-frontiers"]
    output.mkdir()
    with subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        for spec in sorted(cases, key=lambda r: r["case"]):
            case, scene = spec["case"], spec["scene"]
            source = traces[case]
            trace = source["trace"]
            last = spec["scored_actions"]
            assert last == source["navigation"]["scored_actions"] == causal[case]["last"]
            packets = verified_json(OBSERVATIONS / scene / "observations.json", causal[case]["observation_sha256"])
            obs, = [r["samples"] for r in packets["cases"] if r["case"] == case and r["channel"] == "consolidated"]
            assert all(s["step"] <= last and s["position_xyz"] == trace["positions"][s["step"]] for s in obs)
            steps, locations = ap_prefix(causal[case])
            geometry_path = manifest_path.parent / f"{case}.geometry.json"
            geometry = verified_json(geometry_path, spec["geometry_sha256"])
            mesh = SOURCE / f"{scene}.navmesh"
            assert digest(mesh) == spec["mesh_sha256"] == source["mesh_sha256"]
            mesh_key = str(mesh.relative_to(ROOT))
            geometry["navmesh"] = mesh_key
            geometry["source_sha256"][mesh_key] = spec["mesh_sha256"]
            finder = habitat_sim.PathFinder()
            assert finder.load_nav_mesh(str(mesh))
            path, config, definition = definitions[scene]
            _, episodes, _ = load_scene(path, definition, config, split="train")
            episode = {**episodes["episodes"][source["source_row"]], "start_position": trace["positions"][0]}
            floor, = geometry["floors"]
            rule = SingleFloor(finder, geometry["floors"][floor]["y"], config["floor_tolerance_m"],
                               profile["stop_radius_m"], profile["max_actions"])
            map_steps = range(0, last, HOLDOUT_STEP_STRIDE)
            target = output / f"{case}.map.jsonl.gz"
            frames, drift = capture.capture_map(
                {"case": case, "decisions": [{"step": step} for step in map_steps]},
                (geometry_path, geometry, {}, None, episode), trace, profile, gpu, worker, target)
            positions = np.asarray(trace["positions"][:frames])
            cells, cursor, valid, no_ap, start_count = {}, 0, 0, 0, len(rows)
            with PointRSSI(RADIO_PYTHON, geometry_path, radio_env()) as radio, gzip.open(target, "rt") as maps:
                history = radio.sample_many(floor, positions.tolist())
                for step in map_steps:
                    at, snapshot = json.loads(next(maps))
                    assert at == step
                    options = candidates_at(step, snapshot, positions, episode, rule)
                    valid += len(options)
                    if not options:
                        continue
                    index = bisect_right(steps, step) - 1
                    if index < 0 or locations[index] is None:
                        no_ap += len(options)
                        continue
                    cursor = observed_prefix(positions, history, cursor, step, cells)
                    xz = np.array(options)[:, [0, 2]]
                    values = extended_features(cells, xz, locations[index], ObservedMap(snapshot), positions[step, [0, 2]])
                    labels = radio.sample_many(floor, options)
                    for i, ((x, z), value, label) in enumerate(zip(xz, values, labels), 1):
                        assert label is not None
                        rows.append(dict(case=case, scene=scene, step=step, candidate=i, x=x, z=z,
                                         truth_dbm=label, **value))
                assert not maps.readline()
            receipts[case] = {"frames": frames, "snapshots": len(map_steps), "pose_drift_m": drift, "valid": valid,
                              "no_ap": no_ap, "scored": len(rows) - start_count, "maps_sha256": digest(target),
                              "geometry_sha256": spec["geometry_sha256"], "mesh_sha256": spec["mesh_sha256"],
                              "observation_sha256": causal[case]["observation_sha256"]}
            print(case, receipts[case], flush=True)
        pickle.dump(None, worker.stdin, protocol=4)
        worker.stdin.flush()
        if worker.wait() != 0:
            raise RuntimeError("VLFM map worker failed")
    assert {r["scene"] for r in rows} == HOLDOUT_SCENES
    save_rows(output / "features.csv", rows)
    write(output / "protocol.json", {"commit": commit(), "cohort": sorted(HOLDOUT_SCENES),
          "profile_sha256": meta["execution_profile_sha256"], "vlfm_revision": meta["policy_revision"],
          "captures": receipts, "selection_sha256": digest(frozen_path), "csi_sha256": CAUSAL_SHA,
          "archive_sha256": TRACE_SHA, "manifest_sha256": manifest_sha, "capture_sha256": CAPTURE_SHA,
          "feature_sha256": digest(output / "features.csv"), "step_stride": HOLDOUT_STEP_STRIDE,
          "max_frontiers": HOLDOUT_MAX_FRONTIERS, "gpu": gpu})
    score(output, rows, ["legacy", "propem", verify_frozen(frozen_path)["selected"]])


def save_rows(path, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def predictions(row):
    matched = int(row["matched_count"]) >= 2
    close_clear = (float(row["nearest_m"]) <= 1.5 and int(row["nearest_bridge_hits"]) == 0
                   and float(row["nearest_bridge_unknown_m"]) <= 0.25)
    fallback = "nearest_dbm" if close_clear else "modal_dbm"
    legacy = float(row["matched_dbm"] if matched else row[fallback])
    support = row["same_side_dbm"] not in (None, "")
    rule = float(row["same_side_dbm"]) if support else legacy
    return {"legacy": (legacy, not matched), "propem": (float(row["propem_dbm"]), not matched),
            "same_side": (rule, not support),
            **{name: (rule if support else float(row["wall_" + name + "_dbm"]), not support) for name in MATCH_MODES}}


def measure(rows, method):
    errors = np.array([abs(r[method] - float(r["truth_dbm"])) for r in rows])
    insufficient = np.array([r[method + "_insufficient"] for r in rows])
    return {"count": len(rows), "within_3db": int((errors <= 3).sum()), "within_5db": int((errors <= 5).sum()),
            "mae_db": float(errors.mean()), "insufficient": int(insufficient.sum()),
            "supported_within_3db": int(((errors <= 3) & ~insufficient).sum())}


def score(output, rows, methods):
    methods = list(dict.fromkeys(methods))
    scored = []
    first = {}
    for row in rows:
        entry = {k: row[k] for k in KEY}
        for name, (value, insufficient) in predictions(row).items():
            if name in methods:
                entry.update({name: value, name + "_insufficient": insufficient})
        scored.append(entry)
        first.setdefault((entry["case"], float(entry["x"]), float(entry["z"])), entry)
    groups = {"all": scored, "first_coordinate": list(first.values())}
    for name in sorted({r["scene"] for r in scored} | {r["case"] for r in scored}):
        groups[name] = [r for r in scored if name in (r["scene"], r["case"])]
    scores = {name: {method: measure(group, method) for method in methods} for name, group in groups.items()}
    save_rows(output / "predictions.csv", scored)
    write(output / "summary.json", scores)
    print(json.dumps(scores["all"], sort_keys=True), flush=True)
    return scores


def verify_frozen(path):
    data = json.loads(path.read_bytes())
    assert data["source_sha256"] == BASE_SHA and data["selected"] in METHODS[2:]
    assert data["execution_commit"] == commit()
    assert data["script_sha256"] == digest(Path(__file__))
    assert data["predictor_sha256"] == digest(ROOT / "scripts/objectnav_rssi_wall_match.py")
    return data


def develop(output):
    from audit_objectnav_frontier_numeric_inputs import development, read_csv

    baseline = read_csv(BASE_FEATURES, BASE_SHA)
    rows, source = development(extended_features)
    assert len(rows) == 4275 and {r["scene"] for r in rows} == DEVELOPMENT_SCENES
    for archived, current in zip(baseline, rows):
        for key, actual in archived.items():
            if key in ("case", "scene"):
                assert current[key] == actual
            else:
                assert math.isclose(float(current[key]), float(actual), rel_tol=0.0, abs_tol=1e-9)
    output.mkdir()
    save_rows(output / "features.csv", rows)
    scores = score(output, rows, METHODS)["all"]
    assert scores["legacy"]["within_3db"] == 2191
    selected = max(METHODS[2:], key=lambda m: (scores[m]["within_3db"], -scores[m]["mae_db"]))
    write(output / "frozen_selection.json", {"execution_commit": commit(), "script_sha256": digest(Path(__file__)),
          "predictor_sha256": digest(ROOT / "scripts/objectnav_rssi_wall_match.py"),
          "source_sha256": BASE_SHA, "source": source, "scenes": sorted(DEVELOPMENT_SCENES),
          "features_sha256": digest(output / "features.csv"), "summary_sha256": digest(output / "summary.json"),
          "selection_rule": "Maximize full-development ±3 dB count, then minimize MAE among new methods.",
          "selected": selected, "independent_scenes": sorted(HOLDOUT_SCENES)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", choices=("development", "holdout"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--gpu", type=int)
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    if args.cohort == "development":
        develop(args.output)
    elif args.gpu is None or args.selection is None:
        parser.error("Holdout extraction requires --gpu and --selection")
    else:
        fresh_holdout(args.output, args.gpu, args.selection)
