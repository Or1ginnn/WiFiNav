#!/usr/bin/env python3
"""Check a bounded nearest-reading correction on the earlier local RSSI archive."""
import argparse
import csv
from pathlib import Path
from statistics import mean, median

from audit_objectnav_frontier_prediction import commit, digest, write

FEATURES = {
    "development": ("development01", "8f8bb4e9185594322e9dff31b6f11d3e617c13621315d7a58b07e91da99892af"),
    "scene_disjoint": ("holdout02", "7f80cbee5099edb5a43c49538debf84132b2b2f0d8a9f7d99f8a46d7c6454bb0"),
}
THRESHOLD_DBM = -75.
REACH_M = 2.5
UNKNOWN_BRIDGE_M = .65
METHODS = ("distance_dbm", "nearest_dbm", "supported_downward")


def supported(row):
    return (row["nearest_m"] <= REACH_M and row["nearest_bridge_hits"] == 0
            and row["nearest_bridge_unknown_m"] <= UNKNOWN_BRIDGE_M)


def supported_downward(row):
    if supported(row):
        return min(row["distance_dbm"], row["nearest_dbm"])
    return row["distance_dbm"]


def score(rows):
    weak = [r for r in rows if r["truth_dbm"] < THRESHOLD_DBM]
    misses = [r for r in weak if r["distance_dbm"] >= THRESHOLD_DBM]
    caught = [r for r in weak if r["distance_dbm"] < THRESHOLD_DBM]
    good = [r for r in rows if r["truth_dbm"] >= THRESHOLD_DBM and r["distance_dbm"] >= THRESHOLD_DBM]

    def evidence(sample):
        if not sample:
            return None
        return {
            "count": len(sample),
            "unknown_ray_half": sum(r["unknown_m"] >= .5 * r["ap_distance_m"] for r in sample),
            "mismatch_expected_nearest": sum(r["nearest_dbm"] < THRESHOLD_DBM for r in sample),
            "supported_nearest": sum(map(supported, sample)),
            "supported_weak_nearest": sum(supported(r) and r["nearest_dbm"] < THRESHOLD_DBM for r in sample),
            "two_matched": sum(r["matched_count"] >= 2 for r in sample),
            "median_unknown_bridge_m": median(r["nearest_bridge_unknown_m"] for r in sample),
            "signed_error_db": mean(r["distance_dbm"] - r["truth_dbm"] for r in sample),
        }

    methods = {}
    for method in METHODS:
        weak_as_safe, safe_as_weak, errors, weak_errors = 0, 0, [], []
        for row in rows:
            truth, predicted = row["truth_dbm"], row[method]
            errors.append(abs(truth - predicted))
            if truth < THRESHOLD_DBM:
                weak_errors.append(abs(truth - predicted))
                weak_as_safe += predicted >= THRESHOLD_DBM
            else:
                safe_as_weak += predicted < THRESHOLD_DBM
        methods[method] = {
            "weak_as_safe": weak_as_safe, "safe_as_weak": safe_as_weak,
            "within_3": sum(e <= 3. for e in errors), "within_5": sum(e <= 5. for e in errors),
            "mae_db": mean(errors), "weak_mae_db": mean(weak_errors) if weak_errors else None,
        }
    return {
        "count": len(rows), "weak": len(weak),
        "changed": sum(r["supported_downward"] < r["distance_dbm"] for r in rows),
        "evidence": {"misses": evidence(misses), "caught": evidence(caught), "correct_safe": evidence(good)},
        "methods": methods,
    }


def run(archive, output):
    data, scenes, examples = {}, {}, []
    for split, (directory, pin) in FEATURES.items():
        path = archive / directory / "features.csv"
        if digest(path) != pin:
            raise ValueError("Local feature snapshot changed")
        rows = []
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                core = {key: row[key] for key in ("scene", "case")}
                values = {key: float(row[key]) for key in
                          ("step", "candidate", "x", "z", "truth_dbm", "distance_dbm", "nearest_dbm",
                           "nearest_m", "nearest_bridge_hits", "nearest_bridge_unknown_m", "matched_count",
                           "unknown_m", "ap_distance_m")}
                record = {**core, **values}
                record["supported_downward"] = supported_downward(record)
                rows.append(record)
        scenes[split] = sorted({r["scene"] for r in rows})
        unique = {}
        for row in rows:
            key = row["case"], row["x"], row["z"]
            if key not in unique or row["step"] < unique[key]["step"]:
                unique[key] = row
        data[split] = {"input_sha256": pin, "all": score(rows), "earliest_per_position": score(list(unique.values())),
                       "per_scene": {scene: score([r for r in rows if r["scene"] == scene]) for scene in scenes[split]}}
        selected = [r for r in rows if r["supported_downward"] < THRESHOLD_DBM <= r["distance_dbm"]]
        examples.extend({"split": split, **r} for r in selected)
    if set(scenes["development"]) & set(scenes["scene_disjoint"]):
        raise ValueError("Local cohorts overlap by scene")
    write(output, {"commit": commit(), "script_sha256": digest(Path(__file__)),
                   "channel": "older_multiwall_with_estimated_AP", "rules": {
                       "reach_m": REACH_M, "unknown_bridge_m": UNKNOWN_BRIDGE_M, "threshold_dbm": THRESHOLD_DBM},
                   "scenes": scenes, "splits": data, "changed_threshold": examples})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.archive, args.output)
