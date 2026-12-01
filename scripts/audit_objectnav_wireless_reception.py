#!/usr/bin/env python3
"""Produce paired CSI and RSSI observations at every frozen receiver sampling point."""
import argparse
import base64
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_ap_receiver import (
    FREQUENCIES, FREQUENCY, MIN_SNR_DB, PROFILE, RAY_SAMPLES, RX_NOISE_DBM, TURN_DEGREES, TX_DBM,
    frozen_geometry, make_scene, sampled_receiver_poses, simulate,
)
from audit_objectnav_ap_reproduction import PINS
from audit_objectnav_frontier_prediction import ROOT, SOURCE, commit, digest, verified_json, write
from objectnav_receiver_v2 import VERTEX_TOLERANCE_M

REFERENCE = ROOT / "runtime/diagnostics/objectnav_ap_receiver_full_20261201/attempt01"
REFERENCE_PINS = {
    "manifest.json": "97ca71d38e8ced7726bd09115863571a11d3a319346b22258511ec6245b87aa3",
    "results.json": "db998d866ae1b9879331f316df27ac2d7efcf579dc04fd6543fc2edf583b47a8",
}
MAX_INTERACTIONS = 3
ANTENNAS = 4
CSI_SHAPE = (ANTENNAS, len(FREQUENCIES))
CAPTURE_DBM = RX_NOISE_DBM + MIN_SNR_DB


def freeze(out, receiver_revision="v2"):
    reference = verified_json(REFERENCE / "manifest.json", REFERENCE_PINS["manifest.json"])
    baseline = reference_results()
    rows = {row["case"]: row for row in reference["cases"]}
    if len(rows) != 20 or rows.keys() != baseline.keys() or not reference["settings"]["full_trace"]:
        raise ValueError("Expected twenty pinned complete trajectories")
    settings = {"receiver_revision": receiver_revision}
    if receiver_revision == "v2":
        settings["vertex_tolerance_m"] = VERTEX_TOLERANCE_M
    write(out, {
        "execution_commit": commit(),
        "reference": REFERENCE_PINS,
        "source": reference["source"],
        "source_pins": PINS,
        "cases": [rows[key] for key in baseline],
        "settings": {
            **settings,
            "max_interactions": MAX_INTERACTIONS, "antennas": ANTENNAS,
            "center_hz": FREQUENCY, "frequency_offsets_hz": FREQUENCIES.tolist(), "bandwidth_hz": 80e6,
            "tx_dbm": TX_DBM, "noise_dbm": RX_NOISE_DBM, "capture_dbm": CAPTURE_DBM,
            "samples_per_source": RAY_SAMPLES, "sample_grid_m": .25,
            "csi_format": "complex64-le", "deterministic_ray_solver": True,
            "shape_per_packet": CSI_SHAPE,
        },
    })


def reference_results():
    return {row["case"]: row for row in
            verified_json(REFERENCE / "results.json", REFERENCE_PINS["results.json"])["tasks"]}


def serialize_observations(indexes, xyz, heading, packets):
    """Export packet observations. No simulated path labels, RSSI truth, or AP coordinates."""
    samples, matrices = [], []
    for step, point, yaw, packet in zip(indexes, xyz, heading, packets, strict=True):
        record = {"step": int(step), "position_xyz": point.tolist(), "yaw_deg": float(np.rad2deg(yaw) % 360),
                  "received": packet is not None, "rssi_dbm": None, "csi_index": None}
        if packet is not None:
            rssi, channel = packet
            if channel.shape != CSI_SHAPE or not np.isfinite(channel).all() or not math.isfinite(rssi):
                raise ValueError("Malformed CSI or RSSI")
            record.update(rssi_dbm=rssi, csi_index=len(matrices))
            matrices.append(np.asarray(channel, dtype="<c8"))
        samples.append(record)
    return {"samples": samples, "csi_base64": base64.b64encode(b"".join(m.tobytes() for m in matrices)).decode("ascii")}


def replay(manifest_path, scene, directory):
    import drjit as dr
    import mitsuba as mi

    dr.set_thread_count(2)
    manifest = json.loads(manifest_path.read_bytes())
    if manifest["execution_commit"] != commit() or manifest["reference"] != REFERENCE_PINS:
        raise ValueError("Unexpected manifest version")
    settings = manifest["settings"]
    revision = settings.get("receiver_revision", "v1")
    if revision not in {"v1", "v2"} or (revision == "v2" and settings.get("vertex_tolerance_m") != VERTEX_TOLERANCE_M):
        raise ValueError("Unknown receiver revision or specular tolerance")
    verified_json(PROFILE, manifest["source"]["profile_sha256"])
    baseline = reference_results()
    source = {row["case"]: row for row in verified_json(SOURCE / "results.json", PINS["results.json"])
              if row["track"] == "no_signal"}
    rows = [row for row in manifest["cases"] if row["scene"] == scene]
    if not rows:
        raise ValueError(f"No frozen trajectories for {scene}")
    directory.mkdir()
    world, structure = make_scene(frozen_geometry(rows[0]["case"], rows[0]), directory)
    observations, diagnostics = [], []
    for row in rows:
        case = row["case"]
        geom = frozen_geometry(case, row)
        original = source[case]
        last = original["navigation"]["scored_actions"]
        trace = original["trace"]
        ref = baseline[case]
        old_end = ref["checkpoints"][str(ref["episode_end_step"])]
        if last != ref["episode_end_step"] or [p[::2] for p in trace["positions"][:last+1]] != old_end["trajectory_xz"]:
            raise ValueError(f"Scored trace changed for {case}")
        indexes, xyz, offsets, heading = sampled_receiver_poses(trace, geom, TURN_DEGREES, last)
        truth, packets, evidence = simulate(world, structure, geom, row, xyz, offsets,
                                            max_interactions=settings["max_interactions"],
                                            deterministic=settings["deterministic_ray_solver"],
                                            consolidate_rays=revision == "v2")
        if len(indexes) != old_end["sample_count"] or truth != old_end["ap"]:
            raise ValueError(f"AP or sample membership changed for {case}")
        observations.append({
            "case": case, "scene": scene, "floor": row["floor"], "category": row["category"],
            "final_step": last, "trajectory_xz": old_end["trajectory_xz"],
            **serialize_observations(indexes, xyz, heading, packets),
        })
        diagnostics.append({"case": case, "ap_xz": truth, "samples": evidence})
        print(case, last, len(packets), sum(packet is not None for packet in packets), flush=True)
    receipt = {"execution_commit": commit(), "manifest_sha256": digest(manifest_path), "backend": mi.variant()}
    write(directory / "observations.json", {**receipt, "tasks": observations})
    write(directory / "diagnostics.json", {**receipt, "tasks": diagnostics})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="stage", required=True)
    frozen = commands.add_parser("freeze")
    frozen.add_argument("output", type=Path)
    frozen.add_argument("--receiver-revision", choices=("v1", "v2"), default="v2")
    scene = commands.add_parser("scene")
    scene.add_argument("manifest", type=Path)
    scene.add_argument("scene")
    scene.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.stage == "freeze":
        freeze(args.output, args.receiver_revision)
    else:
        replay(args.manifest, args.scene, args.directory)


if __name__ == "__main__":
    main()
