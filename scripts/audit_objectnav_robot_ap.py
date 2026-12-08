"""Replay the original development 20 with robot-frame AP estimation and offline XZ scoring."""
import argparse
import base64
from concurrent.futures import ProcessPoolExecutor
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_ap_random20 import source_traces
from audit_objectnav_ap_tracking import metrics
from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from audit_objectnav_receiver_v2 import COHORTS
from objectnav_robot_ap import RobotAP, action_odometry

BASE = ROOT / "runtime/diagnostics"
PACKETS = BASE / "objectnav_receiver_v2_20261201/attempt02/development"
PACKET_RESULT_SHA = "1ab34483d56c7d8b977791b245c8f701bc044bf06f3a7e08310b7cd6210fe27d"


def basis(yaw):
    # Rows are episode-forward and episode-left expressed in Habitat (X,Z).
    return np.array([[-math.sin(yaw), -math.cos(yaw)], [-math.cos(yaw), math.sin(yaw)]])


def predict(poses, observations, checkpoints):
    estimator = RobotAP()
    timeline = []
    for step, pose in enumerate(poses):
        packet = observations.get(step)
        if step in observations:
            estimator.observe(pose, packet)
        if packet is not None or step in checkpoints:
            timeline.append(estimator.estimate(step))
    return timeline


def run(job):
    spec, old, trace, output = job
    key = spec["case"]
    source = PACKETS / spec["scene"] / "observations.json"
    data = json.loads(source.read_bytes())
    if data["manifest_sha256"] != COHORTS["development"][1]:
        raise ValueError("Receiver manifest mismatch")
    record, = (r for r in data["cases"] if r["case"] == key and r["channel"] == "consolidated")
    samples = record["samples"]
    phase = np.frombuffer(base64.b64decode(record["csi_base64"], validate=True), dtype="<c8").reshape(-1, 4, 64)
    observations = {s["step"]: (s["rssi_dbm"], phase[s["csi_index"]]) if s["received"] else None for s in samples}
    last = old["last"]
    checkpoints = sorted({last, *(s for s in (25, 50) if s <= last)})
    actions = trace["actions"][:last]
    if len(actions) != last or samples[0]["step"] != 0 or max(observations) > last:
        raise ValueError("Inconsistent packet timeline")
    poses = list(action_odometry(actions))
    primary = predict(poses, observations, checkpoints)
    write(output / (key + ".robot.json"), primary)

    # Privileged fields first read here, after primary coordinates have been saved.
    geom = verified_json(COHORTS["development"][0].parent / (key + ".geometry.json"), spec["geometry_sha256"])
    _, qy, _, qw = geom["tasks"][0]["start_rotation"]
    axes = basis(2 * math.atan2(qy, qw))
    world = np.asarray(trace["positions"][:last+1])[:, [0, 2]]
    start = world[0]
    relative = (world - start) @ axes.T
    truth = old["consolidated"]["legacy"]["checkpoints"][str(last)]["ap"]
    control = predict([(x, y, p[2]) for (x,y),p in zip(relative, poses, strict=True)], observations, checkpoints)
    result = {}
    for name, sequence in (("actions", primary), ("ideal_relative_pose", control)):
        rows = {}
        for row in sequence:
            if row["step"] in checkpoints:
                xy = row["xy_m"]
                xz = None if xy is None else (start + np.asarray(xy) @ axes).tolist()
                error = math.dist(xz, truth) if xz is not None else None
                rows[str(row["step"])] = {**row, "habitat_xz_m": xz, "error_m": error}
        result[name] = rows
    drift = np.linalg.norm(np.asarray(poses)[:, :2] - relative, axis=1)
    return {"case": key, "last": last, "true_ap_xz": truth, "observation_sha256": digest(source),
            "odometry_final_error_m": float(drift[-1]), "odometry_max_error_m": float(drift.max()), **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    manifest = verified_json(*COHORTS["development"])
    records = verified_json(PACKETS / "results.json", PACKET_RESULT_SHA)
    old = {r["case"]: r for r in records["cases"]}
    traces = source_traces()
    jobs = [(s, old[s["case"]], traces[s["case"]]["trace"], args.output) for s in manifest["cases"]]
    with ProcessPoolExecutor(max_workers=4) as pool:
        cases = list(pool.map(run, jobs))
    summary = {}
    for name in ("actions", "ideal_relative_pose"):
        summary[name] = {}
        for label in ("25", "50", "final"):
            rows = [c[name][str(c["last"]) if label == "final" else label] for c in cases
                    if label == "final" or label in c[name]]
            summary[name][label] = metrics([r["error_m"] for r in rows])
    write(args.output / "results.json", {"commit": commit(), "frame": "reset_forward_left_m",
          "profile": manifest["source"], "manifest_sha256": COHORTS["development"][1],
          "receiver_results_sha256": PACKET_RESULT_SHA, "cases": cases, "summary": summary})
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
