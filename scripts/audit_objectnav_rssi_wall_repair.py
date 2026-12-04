#!/usr/bin/env python3
"""Audit the frozen RSSI failures and score repairs on identical observation prefixes."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import csv
import gzip
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_rssi_wall_match import BASE_FEATURES, BASE_SHA, DIAG, KEY, predictions, save_rows

PRIOR = DIAG / "objectnav_rssi_wall_match_20261204/holdout01"
PRIOR_PROTOCOL_SHA = "f4ec7116675667e02d64c542f722961a8d93bde315a65f5c6617f496228f23bd"
STAGES = ("distance", "bridge_obstacle", "bridge_unknown", "ap_crossings", "ap_unknown", "ap_thickness")


def audited_features(cells, points, ap, observed, robot):
    from audit_objectnav_frontier_numeric_inputs import numeric_features
    from objectnav_rssi_wall_match import wall_match

    base = numeric_features(cells, points, ap, observed, robot)
    detail = wall_match(cells, points, ap, observed, audit=True)
    return [a | b for a, b in zip(base, detail)]


def verify_rows(rows, reference):
    assert len(rows) == len(reference)
    for before, after in zip(reference, rows):
        for key, expected in before.items():
            value = after[key]
            if key in ("scene", "case") or expected == "":
                assert value == (expected if expected else None), (key, expected, value)
            else:
                assert math.isclose(float(value), float(expected), rel_tol=0., abs_tol=1e-9), (key, expected, value)


def read_rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def replay_prior():
    from audit_objectnav_ap_local_map import ObservedMap
    from audit_objectnav_ap_random20 import source_traces
    from audit_objectnav_frontier_risk_transfer import CAUSAL_SHA, CSI_ROOT, ap_prefix
    from audit_objectnav_receiver_v2 import COHORTS
    from objectnav_rssi_sensor import PointRSSI
    from run_objectnav_eval import RADIO_PYTHON
    from run_objectnav_vlfm_rssi_pilot import radio_env
    from run_objectnav_vlfm_rssi_prediction import observed_prefix

    protocol = verified_json(PRIOR / "protocol.json", PRIOR_PROTOCOL_SHA)
    source_path = PRIOR / "features.csv"
    assert digest(source_path) == protocol["feature_sha256"]
    reference = read_rows(source_path)
    by_case = defaultdict(lambda: defaultdict(list))
    for row in reference:
        by_case[row["case"]][int(row["step"])].append(row)
    traces = source_traces()
    manifest_path, manifest_sha = COHORTS["development"]
    assert manifest_sha == protocol["manifest_sha256"]
    specs = {r["case"]: r for r in verified_json(manifest_path, manifest_sha)["cases"]}
    timeline = {r["case"]: r for r in verified_json(CSI_ROOT / "causal_candidates.json", CAUSAL_SHA)["cases"]
                if r["cohort"] == "development"}
    result = []
    for case in by_case:
        receipt = protocol["captures"][case]
        frames = np.asarray(traces[case]["trace"]["positions"][:receipt["frames"]])
        geometry = manifest_path.parent / f"{case}.geometry.json"
        spec = specs[case]
        assert digest(geometry) == spec["geometry_sha256"] == receipt["geometry_sha256"]
        maps = PRIOR / f"{case}.map.jsonl.gz"
        assert digest(maps) == receipt["maps_sha256"]
        ap_steps, ap_locations = ap_prefix(timeline[case])
        cells, cursor = {}, 0
        with PointRSSI(RADIO_PYTHON, geometry, radio_env()) as radio, gzip.open(maps, "rt") as stream:
            readings = radio.sample_many(spec["floor"], frames.tolist())
            for line in stream:
                step, snapshot = json.loads(line)
                expected = by_case[case].pop(step, [])
                if not expected:
                    continue
                cursor = observed_prefix(frames, readings, cursor, step, cells)
                ap_index = bisect_right(ap_steps, step) - 1
                assert ap_index >= 0 and ap_locations[ap_index] is not None
                xz = np.array([[float(r["x"]), float(r["z"])] for r in expected])
                estimates = audited_features(cells, xz, ap_locations[ap_index], ObservedMap(snapshot), frames[step, [0, 2]])
                for row, detail in zip(expected, estimates):
                    result.append({key: row[key] for key in KEY} | detail)
        assert not by_case[case]
    verify_rows(result, reference)
    return result


def block(row):
    for stage in STAGES:
        if int(row["after_" + stage]) < 2:
            return stage
    return "signal_disagreement"


def diagnostics(rows, target):
    from collections import Counter

    target.mkdir()
    records = []
    for row in rows:
        values = predictions(row)
        legacy, _ = values["legacy"]
        bridge, insufficient = values["bridge"]
        truth = float(row["truth_dbm"])
        records.append({**row, "legacy": legacy, "bridge": bridge, "insufficient": insufficient,
                        "first_blocker": block(row) if insufficient else "",
                        "old_error_db": abs(legacy - truth), "bridge_error_db": abs(bridge - truth)})
    insufficient = [r for r in records if r["insufficient"]]
    groups = {"insufficient": insufficient, **{
        f"regression_{error}db": [r for r in insufficient if r["old_error_db"] <= error < r["bridge_error_db"]]
        for error in (3, 5)}}
    summary = {}
    for name, group in groups.items():
        summary[name] = {"count": len(group), "first": dict(Counter(r["first_blocker"] for r in group)),
            "relax_one_adds_support": {k: sum(r["same_count"] < 2 <= r["without_" + k] for r in group) for k in STAGES},
            "nearest_median_m": float(np.median([r["nearest_m"] for r in group])),
            "bridge_unknown_median_m": float(np.median([r["close_known_boundary_m"] for r in group])),
            "target_ray_unknown_median": float(np.median([r["target_ray_unknown_fraction"] for r in group])),
            "nearest_choice_count": sum(r["nearest_m"] <= 1.5 and r["nearest_bridge_hits"] == 0
                                        and r["nearest_bridge_unknown_m"] <= .25 and r["matched_count"] < 2
                                        for r in group)}
    save_rows(target / "features.csv", rows)
    save_rows(target / "diagnostics.csv", records)
    write(target / "diagnosis.json", summary)
    write(target / "protocol.json", {"commit": commit(), "source_sha256": PRIOR_PROTOCOL_SHA,
                                     "feature_sha256": digest(target / "features.csv")})
    print(json.dumps(summary), flush=True)


def develop(target):
    from audit_objectnav_frontier_numeric_inputs import development, read_csv

    rows, source = development(audited_features)
    verify_rows(rows, read_csv(BASE_FEATURES, BASE_SHA))
    assert len(rows) == 4275
    target.mkdir()
    save_rows(target / "features.csv", rows)
    write(target / "protocol.json", {"commit": commit(), "source": source, "source_sha256": BASE_SHA,
                                     "feature_sha256": digest(target / "features.csv")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("diagnose", "development"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.mode == "diagnose":
        diagnostics(replay_prior(), args.output)
    else:
        develop(args.output)
