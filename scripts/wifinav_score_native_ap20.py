"""Feed only native pose and archived packets into RobotAP. Score after saving predictions."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_frontier_prediction import ROOT, commit, digest, verified_json, write
from wifinav_native_ap20 import checkpoints

PRIOR = ROOT / "runtime/diagnostics/objectnav_robot_ap_20261208/replay01/results.json"
PRIOR_SHA = "ae8a9d55b08ac4efc21b026da955eedac5ab5aea5aa84b9911eaf4069324937d"


def packets(record, last):
    phase = np.frombuffer(base64.b64decode(record["csi_base64"], validate=True), "<c8").reshape(-1, 4, 64)
    result = {}
    used = []
    for sample in record["samples"]:
        step = sample["step"]
        if step <= max(result, default=-1) or step > last:
            raise ValueError("Packet outside the frozen prefix or out of sequence")
        if sample["received"]:
            index = sample["csi_index"]
            used.append(index)
            result[step] = (sample["rssi_dbm"], phase[index])
        else:
            result[step] = None
    if 0 not in result or sorted(used) != list(range(len(phase))):
        raise ValueError("Packet mismatch")
    return result


def map_cell(view, xy):
    if xy is None:
        return None
    directions = np.array([view["column_step_xy"], view["row_step_xy"]])
    px = (xy - np.array(view["first_center_xy"])) @ np.linalg.inv(directions)
    col, row = np.rint(px).astype(int)
    state = np.frombuffer(base64.b64decode(view["state_b64"]), np.uint8).reshape(view["shape"])
    if 0 <= row < len(state) and 0 <= col < state.shape[1]:
        return ["unknown", "free", "obstacle"][state[row, col]]
    return "outside_crop"


def estimate(job):
    from audit_objectnav_robot_ap import PACKETS, COHORTS, predict
    spec, source, expected_hash, output = job
    key, last = spec["case"], spec["scored_actions"]
    native = json.loads(source.read_bytes())
    if (native["case"] != key or native["last"] != last or len(native["poses"]) != last+1
            or sorted(map(int, native["maps"])) != checkpoints(last)):
        raise ValueError("Map or pose timeline mismatch")
    data = verified_json(PACKETS/spec["scene"]/"observations.json", expected_hash)
    if data["manifest_sha256"] != COHORTS["development"][1]:
        raise ValueError("Receiver manifest mismatch")
    record, = (r for r in data["cases"] if r["case"] == key and r["channel"] == "consolidated")
    observations = packets(record, last)
    timeline = predict(native["poses"], observations, checkpoints(last))
    write(output/(key+".prediction.json"), timeline)
    print(key, "estimated", flush=True)


def score(spec, source, old, output, initial):
    from audit_objectnav_robot_ap import COHORTS, basis
    key = spec["case"]
    native = json.loads(source.read_bytes())
    timeline = json.loads((output/(key+".prediction.json")).read_bytes())
    geom = verified_json(COHORTS["development"][0].parent/(key+".geometry.json"), spec["geometry_sha256"])
    _, qy, _, qw = geom["tasks"][0]["start_rotation"]
    axes = basis(2*math.atan2(qy, qw))
    start = np.asarray(initial)[[0,2]]
    truth = old["true_ap_xz"]
    target = (truth-start) @ axes.T
    rows = {}
    for row in timeline:
        label = str(row["step"])
        if label not in native["maps"]:
            continue
        if row["views"] != old["actions"][label]["views"]:
            raise ValueError("Effective CSI counts changed")
        xy = row["xy_m"]
        xz = None if xy is None else (start+np.asarray(xy) @ axes).tolist()
        err = None if xy is None else math.dist(xz, truth)
        ideal = old["ideal_relative_pose"][label]
        if ideal["xy_m"] is not None and math.dist(ideal["xy_m"]@axes+start, ideal["habitat_xz_m"]) > 1e-5:
            raise ValueError("Inconsistent reset transform")
        rows[label] = dict(**row, habitat_xz_m=xz, error_m=err, map_cell=map_cell(native["maps"][label], xy))
    return dict(**old, native=rows, true_local_xy=target.tolist(), native_source_sha256=digest(source),
                first_estimate=next((r["step"] for r in timeline if r["xy_m"] is not None), None),
                max_replay_error_m=native["max_replay_error_m"], max_frame_error_m=native["max_frame_error_m"])


def main(folder, output):
    from audit_objectnav_robot_ap import COHORTS, PACKET_RESULT_SHA, metrics
    manifest = verified_json(*COHORTS["development"])
    prior = verified_json(PRIOR, PRIOR_SHA)
    specs = manifest["cases"]
    if (prior["manifest_sha256"] != COHORTS["development"][1] or prior["receiver_results_sha256"] != PACKET_RESULT_SHA
            or [s["case"] for s in specs] != [s["case"] for s in prior["cases"]] or len(specs) != 20):
        raise ValueError("Frozen cases changed")
    parts = list(folder.glob("part*/metadata.json"))
    revisions = set()
    for i in range(len(parts)):
        meta = json.loads((folder/f"part{i}"/"metadata.json").read_bytes())
        if (meta["manifest_sha256"], meta["parts"], meta["index"]) != (COHORTS["development"][1], len(parts), i):
            raise ValueError("Mismatched native map batch")
        revisions.add(meta["commit"])
    if len(revisions) != 1:
        raise ValueError("Capture commits differ")
    jobs = []
    for i, (spec, old) in enumerate(zip(specs, prior["cases"], strict=True)):
        source = folder/f"part{i%len(parts)}"/(spec["case"]+".json")
        if not source.is_file() or spec["scored_actions"] != old["last"]:
            raise ValueError(f"Missing or incompatible trace {source}")
        jobs.append((spec, source, old["observation_sha256"], output))
    output.mkdir(exist_ok=False)
    with ProcessPoolExecutor(max_workers=4) as pool:
        list(pool.map(estimate, jobs))
    from audit_objectnav_ap_random20 import source_traces
    traces = source_traces()
    cases = [score(spec, path, old, output, traces[spec["case"]]["trace"]["positions"][0])
             for (spec, path, _, _), old in zip(jobs, prior["cases"], strict=True)]
    summary = {}
    for label in ("25", "50", "final"):
        rows = [c["native"][str(c["last"]) if label == "final" else label] for c in cases
                if label == "final" or label in c["native"]]
        summary[label] = dict(**metrics([r["error_m"] for r in rows]), states=Counter(r["status"] for r in rows))
    write(output/"results.json", dict(score_commit=commit(), capture_commit=revisions.pop(), prior_sha256=PRIOR_SHA,
          manifest_sha256=COHORTS["development"][1], source=manifest["source"], receiver_sha256=PACKET_RESULT_SHA,
          cases=cases, summary=dict(native=summary, **prior["summary"])))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.folder, args.output)
