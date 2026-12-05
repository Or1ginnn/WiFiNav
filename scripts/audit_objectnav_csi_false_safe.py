#!/usr/bin/env python3
"""Explain weak-signal prediction errors in the frozen known-AP pairing."""
import argparse
import base64
from collections import Counter
import gzip
import json
from pathlib import Path

import numpy as np
from scipy.spatial.distance import cdist

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_known_ap_csi import OBSTRUCTION, EXPECTED_CANDIDATES, read, scene_inputs
from audit_objectnav_frontier_prediction import commit, digest, write
from objectnav_known_ap_csi import (
    FIELD_RIDGE, FIT_MIN, TX_DBM, WAVELENGTH, WEAK_DBM, PacketHistory, path_loss, planar,
    radial_kernel, ranges,
)


def fields(history, n, ap, height, target, adjustment):
    """Reconstruct the frozen fitting steps and remove only the relative phases."""
    past = history.points[:n]
    past_loss = path_loss(ap, past, height)
    target_loss = path_loss(ap, target, height)[0]
    residual = history.readings[:n] + past_loss
    center = np.median(residual)
    distances = cdist(target, past)
    query = radial_kernel(distances)
    gram = radial_kernel(cdist(past, past)) + FIELD_RIDGE * np.eye(n)
    weights = np.linalg.solve(gram, query.T).T[0]
    default = center - target_loss + adjustment
    expected = planar(ap - past) / ranges(past, ap[None], height)
    phase = np.exp(-2j * np.pi / WAVELENGTH * np.einsum("pai,pi->pa", history.offsets[:n], expected))
    phase_adjusted = history.csi[:n] * phase[..., None]
    relative = phase_adjusted * np.exp(-1j * np.angle(phase_adjusted[:, :1, :]))
    normalized = relative.reshape(n, -1) * 10**((past_loss + TX_DBM - center)[:, None] / 20)

    def from_channel(values):
        powered = np.mean(np.abs(1. + weights @ (values - 1.))**2)
        return float(default + 10. * np.log10(max(powered, 1e-8)))

    amplitudes = np.sqrt(np.mean(np.abs(normalized)**2, axis=1, keepdims=True))
    return {"multiscale_rssi": float(default + weights @ (residual - center)),
            "relative_csi_field": from_channel(normalized), "magnitudes_only": from_channel(np.abs(normalized)),
            "packet_rms_amplitude": from_channel(amplitudes),
            "prior_with_map": float(default), "kernel_max": float(query.max()),
            "weight_sum": float(weights.sum())}


def inspect(row, local, ap, height, history, observation, label):
    n = history.count(row["step"])
    if n != row["packets"] or not n:
        raise ValueError("History does not match original predictions")
    target = np.asarray([row["xyz"][::2]])
    past = history.points[:n]
    distances = cdist(target, past)[0]
    nearest = int(np.argmin(distances))
    hits, unknown = local.trace(ap[None], np.concatenate((past, target)))
    span = np.linalg.norm(target[0] - ap)
    neighbor_hits, unknown_to_neighbor = local.trace(target, past)
    attempts = [(sample, truth) for sample, truth in
                zip(observation["samples"], observation["simulator_diagnostics"], strict=True)
                if sample["step"] <= row["step"]]
    received = [truth for sample, truth in attempts if sample["received"]]
    close = distances <= 2.
    # Geometry and clean power are only descriptive diagnostics. The variants below
    # consume the identical historical packets and the original local-map correction.
    predictions = row["predictions"]
    adjustment = predictions["packet_rssi_local"] - predictions["packet_rssi"]
    fitted = fields(history, n, ap, height, target, adjustment) if n >= FIT_MIN else None
    if fitted is not None:
        for key in ("multiscale_rssi", "relative_csi_field"):
            if abs(fitted[key] - predictions[key]) > 1e-8:
                raise ValueError("Diagnostic does not reproduce the scored fit")
    return {
        **row, "rx_attempts": len(attempts), "rx_without_packet": len(attempts) - n,
        "rx_history_below_severe": int((history.readings[:n] < WEAK_DBM).sum()),
        "rx_history_structural_blocked": sum(evidence["blocked"] for evidence in received),
        "history_range_dbm": [float(history.readings[:n].min()), float(history.readings[:n].max())],
        "nearest_packet_m": float(distances[nearest]), "nearest_packet_dbm": float(history.readings[nearest]),
        "nearest_packet_blocked": received[nearest]["blocked"], "packets_within_2m": int(close.sum()),
        "known_occupied_segments_to_nearest": int(neighbor_hits[0, nearest]),
        "unknown_fraction_to_nearest": float(unknown_to_neighbor[0, nearest] / distances[nearest]),
        "target_ap_visible_obstacles": int(hits[0, -1]),
        "target_ap_unknown_fraction": float(unknown[0, -1] / span) if span else 0.,
        "map_adjustment_db": adjustment, "target_reflection": label["reflection"],
        "target_refraction": label["refraction"], "field": fitted,
    }


def run(batch, output):
    frozen_summary = read(batch / "score01/summary.json")
    all_rows, weak = [], []
    pins = {"score_summary_sha256": digest(batch / "score01/summary.json"), "scenes": {}}
    for scene in frozen_summary["per_scene"]:
        scores_path = batch / f"score01/{scene}.json"
        labels_path = batch / f"labels01/{scene}/labels.json"
        scores = read(scores_path)
        labels = read(labels_path)
        if (scores["commit"] != frozen_summary["commit"]
                or digest(labels_path) != scores["label_sha256"]
                or digest(labels_path) != frozen_summary["labels_by_scene"][scene]):
            raise ValueError("Scored archive no longer matches the frozen receipt")
        sources, source_hashes = scene_inputs(scene)
        if source_hashes != scores["input_hashes"]:
            raise ValueError("Historical inputs changed")
        sources = {spec["case"]: (obs, receipt) for spec, obs, receipt, _ in sources}
        pins["scenes"][scene] = {"scores": digest(scores_path), "labels": digest(labels_path)}
        for task in scores["cases"]:
            case = task["case"]
            all_rows.extend(task["rows"])
            targets = [r for r in task["rows"] if r["truth_csi_dbm"] is not None
                       and r["truth_csi_dbm"] < WEAK_DBM and r["packets"]]
            if not targets:
                continue
            obs, receipt = sources[case]
            floor = labels["floors"][task["floor"]]
            ap = np.asarray(floor["ap_xyz"])[::2]
            by_xyz = {tuple(r["xyz"]): r for r in floor["labels"]}
            channel = np.frombuffer(base64.b64decode(obs["csi_base64"], validate=True),
                                    dtype="<c8").reshape(-1, 4, 64)
            history = PacketHistory(obs["samples"], channel)
            path = OBSTRUCTION / f"capture01/{case}.map.jsonl.gz"
            if digest(path) != receipt["sha256"]:
                raise ValueError("Map changed")
            with gzip.open(path, "rt") as stream:
                snapshots = dict(json.loads(line) for line in stream)
            for row in targets:
                local = ObservedMap(snapshots[row["step"]])
                label = by_xyz[tuple(row["xyz"])]
                details = inspect(row, local, ap, floor["height_m"], history, obs, label)
                weak.append({"case": case, "scene": scene, "floor": task["floor"], **details})
    if len(all_rows) != EXPECTED_CANDIDATES or len(weak) != frozen_summary["all"]["truth_csi_dbm"]["received_prefix"]["weak"]:
        raise ValueError("Unexpected candidate or weak row count")
    changes = Counter(
        ("safe" if row["predictions"]["multiscale_rssi"] >= WEAK_DBM else "weak")
        + "_to_" + ("safe" if row["predictions"]["relative_csi_field"] >= WEAK_DBM else "weak")
        for row in weak
    )
    write(output, {"working_tree_base": commit(), "script_sha256": digest(Path(__file__)),
                   "score_commit": frozen_summary["commit"], "manifest_sha256": frozen_summary["manifest_sha256"],
                   "input_hashes": pins, "candidates": len(all_rows), "changes": dict(changes), "rows": weak})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.batch, args.output)
