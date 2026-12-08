#!/usr/bin/env python3
"""Select independent archived episodes by ID before running any RSSI predictions."""
import argparse
import hashlib
from pathlib import Path

from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_rssi_anchor_failures import MANIFEST_SHA
from audit_objectnav_rssi_unknown_scale import DECISION_STRIDE, UNKNOWN_CUTOFF, WEAK_DBM

PARENT = ROOT / "runtime/diagnostics"
DEVELOPMENT = PARENT / "objectnav_rssi_unknown_scale_20261205/attempt04/manifest.json"
VAL = PARENT / "objectnav_val_navmesh5_957_20261129"
VAL_SHA = "51f7b977f1a5ef0ac52beffd89d015a0d2a08a19b969309c0f68e720821fee4b"
ARCHIVE = PARENT / "objectnav_vlfm_20261129_val957"
META_SHA = "8ec9f23b6d042682bf742d6e2e5cff733b099f976b4bf5579a6cf824fbedfc8b"
TRACE_SHA = "6843dc58fd703283c50ba838d2b4ae2a7e0465e64940e6e35e820b944fe2b137"
SEED = "wifinav-rssi-anchors-external-v1"
SCENES = 6
TASKS = 4


def rank(label):
    return hashlib.sha256(f"{SEED}:{label}".encode()).digest()


def freeze(out, *, excluded=(), scene_count=SCENES, task_count=TASKS, seed=SEED):
    def selection_rank(label):
        return hashlib.sha256(f"{seed}:{label}".encode()).digest()

    from run_objectnav_eval import VLFM_APEXNAV_PROFILE

    original = verified_json(DEVELOPMENT, MANIFEST_SHA)
    known = {item["scene"] for item in original["cases"].values()} | set(excluded)
    meta = verified_json(ARCHIVE / "metadata.json", META_SHA)
    formal = verified_json(VAL / "manifest.json", VAL_SHA)
    if meta["manifest_sha256"] != VAL_SHA or meta["track"] != "no_signal":
        raise ValueError("Unexpected navigation cohort")
    verified_json(VLFM_APEXNAV_PROFILE, meta["execution_profile_sha256"])
    archive = verified_json(ARCHIVE / "results.json", TRACE_SHA)
    traces = {(row["scene"], row["trace"]["source_row"]): row for row in archive}
    if len(traces) != len(archive) or len(traces) != meta["tasks"]:
        raise ValueError("Unexpected archived task count")
    selected = sorted((s for s in formal["scenes"] if s["scene"] not in known and len(s["tasks"]) >= task_count),
                      key=lambda s: selection_rank(s["scene"]))[:scene_count]
    if len(selected) != scene_count:
        raise ValueError("Not enough scene-disjoint archived tasks")
    assets = out / "assets"
    assets.mkdir()
    cases = {}
    for spec in selected:
        scene = spec["scene"]
        snapshot = verified_json(VAL / f"{scene}.geometry.json", spec["geometry_sha256"])
        tasks = {r["source_row"]: r for r in snapshot["tasks"]}
        if snapshot["split"] != "val" or snapshot["source_ref"] != spec["source_ref"]:
            raise ValueError("Scene provenance changed")
        selected_rows = sorted((r["source_row"] for r in spec["tasks"]),
                               key=lambda row: selection_rank(f"{scene}.{row}"))[:task_count]
        for row in selected_rows:
            case = f"{scene}.{row}"
            record = traces[scene, row]
            trace = record["trace"]
            task = tasks[row]
            floor = snapshot["floors"][task["floor"]]
            if len(floor["candidates"]) != 1 or record["track"] != "no_signal":
                raise ValueError("Expected one AP and a NoSignal trajectory")
            geometry = {**snapshot, "tasks": [task], "floors": {task["floor"]: floor}}
            path = assets / f"{case}.json"
            write(path, {"geometry": geometry, "trace": trace})
            count = record["navigation"]["scored_actions"]
            if len(trace["positions"]) != len(trace["actions"]) + 1 or not 0 <= count <= len(trace["actions"]):
                raise ValueError("Archived actions and poses differ")
            cases[case] = {"scene": scene, "floor": task["floor"], "scored_actions": count,
                           "assets_sha256": digest(path), "mesh": ".05", "category": task["category"],
                           "profile": str(VLFM_APEXNAV_PROFILE.relative_to(ROOT)),
                           "profile_sha256": meta["execution_profile_sha256"],
                           "scene_seen_in_guard_design": False}
    write(out / "manifest.json", {"commit": commit(), "split": "val_readonly", "cases": cases,
          "source": {"selection_seed": seed, "manifest_sha256": VAL_SHA, "metadata_sha256": META_SHA,
                     "archive_sha256": TRACE_SHA, "development_manifest_sha256": MANIFEST_SHA,
                     "policy_revision": meta["policy_revision"], "model_receipt_sha256": meta["model_receipt_sha256"]},
          "rules": {"unknown_cutoff": UNKNOWN_CUTOFF, "weak_dbm": WEAK_DBM, "stride": DECISION_STRIDE}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    freeze(args.output)
