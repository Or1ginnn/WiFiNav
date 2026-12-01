#!/usr/bin/env python3
"""Replay frozen AP cohorts with the original or corrected receiver, on the same poses."""

import argparse
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_ap_random20 import source_traces
from audit_objectnav_ap_receiver import (
    CHECKPOINTS, TURN_DEGREES, evaluate_packets, frozen_geometry, make_scene,
    sampled_receiver_poses, simulate,
)
from audit_objectnav_frontier_prediction import ROOT, SOURCE, commit, verified_json, write
from audit_objectnav_wireless_reception import MAX_INTERACTIONS, serialize_observations
from audit_objectnav_ap_reproduction import PINS
from objectnav_receiver_v2 import (
    AMBIGUITY_DISTANCE_M, DIRECTION_TOLERANCE, MIN_AGREEMENT, MIN_SCORE_GAP,
    MIN_SUPPORT_DISTINCT_M, VERTEX_TOLERANCE_M, localize,
)

ARCHIVE = ROOT / "runtime/diagnostics"
RANDOM20 = ARCHIVE / "objectnav_ap_random20_20261201/attempt01/manifest.json"
EARLIER20 = ARCHIVE / "objectnav_wireless_reception_20261201/attempt01/manifest.json"
COHORTS = {
    "development": (RANDOM20, "f18d2045e8c15d9430303f5f56441dc6436e2ebd8118d20279d0f3603ab84527"),
    "regression": (EARLIER20, "69aa7142e5d2849209d525d4f3db58be1c1d67b228446e0de817bf0ee92facfe"),
}


def cases_for(cohort):
    location, sha = COHORTS[cohort]
    manifest = verified_json(location, sha)
    if cohort == "development":
        traces = source_traces()
    else:
        traces = {row["case"]: row for row in verified_json(SOURCE / "results.json", PINS["results.json"])
                  if row["track"] == "no_signal"}
    return manifest, traces


def checkpoint_estimates(indexes, xyz, offsets, packets, last, truth):
    result = {}
    for step in sorted({last, *(step for step in CHECKPOINTS if step <= last)}):
        n = int(np.searchsorted(indexes, step, side="right"))
        position = xyz[:n, [0, 2]].copy()
        position[:, 1] *= -1
        bounds = position.min(axis=0) - 8., position.max(axis=0) + 8.
        point, evidence = localize(position, offsets[:n], packets[:n], bounds)
        xz = None if point is None else [point[0], -point[1]]
        result[str(step)] = {**evidence, "point_xz": xz, "error_m": None if xz is None else math.dist(xz, truth)}
    return result


def replay(cohort, scene, target):
    import drjit as dr
    import mitsuba as mi

    dr.set_thread_count(2)
    manifest, traces = cases_for(cohort)
    rows = [row for row in manifest["cases"] if row["scene"] == scene]
    source = COHORTS[cohort][0].parent
    if cohort == "development":
        geometries = [verified_json(source / f"{row['case']}.geometry.json", row["geometry_sha256"]) for row in rows]
    else:
        geometries = [frozen_geometry(row["case"], row) for row in rows]
    target.mkdir()
    world, structure = make_scene(geometries[0], target)
    results, observations = [], []
    for row, geometry in zip(rows, geometries, strict=True):
        task = traces[row["case"]]
        last = task["navigation"]["scored_actions"]
        indexes, xyz, offsets, heading = sampled_receiver_poses(task["trace"], geometry, TURN_DEGREES, last)
        variants = {}
        for name, consolidate in (("original", False), ("consolidated", True)):
            truth, packets, evidence = simulate(world, structure, geometry, row, xyz, offsets,
                                                max_interactions=MAX_INTERACTIONS, deterministic=True,
                                                consolidate_rays=consolidate)
            variants[name] = {
                "legacy": evaluate_packets(row, task["trace"], last, last, indexes, xyz, offsets, truth, packets, evidence),
                "consensus": checkpoint_estimates(indexes, xyz, offsets, packets, last, truth),
                "rays_removed": sum(item.get("duplicate_rays_removed", 0) for item in evidence),
            }
            observations.append({"case": row["case"], "channel": name, **serialize_observations(indexes, xyz, heading, packets),
                                 "simulator_diagnostics": evidence})
        results.append({"case": row["case"], "scene": scene, "floor": row["floor"], "last": last, **variants})
        print(row["case"], last, variants["consolidated"]["consensus"][str(last)], flush=True)
    receipt = {"commit": commit(), "manifest_sha256": COHORTS[cohort][1], "backend": mi.variant()}
    write(target / "results.json", {**receipt, "cases": results})
    write(target / "observations.json", {**receipt, "cases": observations})


def summarize(cohort, folder):
    manifest, _ = cases_for(cohort)
    pieces = [json.loads((folder / scene / "results.json").read_bytes())
              for scene in sorted({row["scene"] for row in manifest["cases"]})]
    if any(part["commit"] != commit() or part["manifest_sha256"] != COHORTS[cohort][1] for part in pieces):
        raise ValueError("Mixed execution versions")
    cases = [row for part in pieces for row in part["cases"]]
    if len(cases) != 20 or {row["case"] for row in cases} != {row["case"] for row in manifest["cases"]}:
        raise ValueError("Missing or duplicated task")
    write(folder / "results.json", {"commit": commit(), "source": manifest["source"],
                                    "manifest_sha256": COHORTS[cohort][1],
                                    "receiver_settings": {
                                        "version": "v2", "backend_by_scene": {part["cases"][0]["scene"]: part["backend"]
                                                                                for part in pieces},
                                        "vertex_tolerance_m": VERTEX_TOLERANCE_M,
                                        "direction_tolerance": DIRECTION_TOLERANCE,
                                        "min_agreement": MIN_AGREEMENT, "min_score_gap": MIN_SCORE_GAP,
                                        "min_support_distinct_m": MIN_SUPPORT_DISTINCT_M,
                                        "ambiguity_distance_m": AMBIGUITY_DISTANCE_M,
                                    }, "cases": cases})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", choices=COHORTS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene")
    args = parser.parse_args()
    if args.scene:
        replay(args.cohort, args.scene, args.output / args.scene)
    else:
        summarize(args.cohort, args.output)


if __name__ == "__main__":
    main()
