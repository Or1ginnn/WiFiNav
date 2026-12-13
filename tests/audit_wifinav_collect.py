"""Read-only crosschecks of a VLFM Train collection, including odometry and packet gaps."""
import argparse
import base64
from collections import Counter
import gzip
import json
from pathlib import Path

from wifinav_collect import check, load, digest, verified, WARMUP, BASE, PACKAGE, INDEX, MAP_SOURCE
from wifinav_v2_references import references


def stall_diagnostic(poses, stalled, physical):
    """Oracle only: ignore zero-displacement commands, retaining every other step."""
    import numpy as np
    deltas = np.diff(poses[:,:2], axis=0)
    deltas[stalled[:-1]] = 0.
    corrected = np.vstack((poses[:1,:2], poses[:1,:2]+np.cumsum(deltas,axis=0)))
    return np.linalg.norm(corrected-physical,axis=1)


def verify_native(view, pose, decision):
    """Verify the native VLFM image axes and identities before any radio scoring."""
    import numpy as np
    axes = np.array([view["column_step_xy"],view["row_step_xy"]])
    check(np.allclose(axes,[[0,-view["step_m"]],[view["step_m"],0]]),"Wrong native axes")
    check(abs(view["heading"]-pose[2]) < 1e-6, "Heading differs")
    points = np.array(view["frontier_xy"]).reshape(-1,2)
    pixels = (np.vstack((pose[:2],points))-view["first_center_xy"]) @ np.linalg.inv(axes)
    check((pixels>=-.500001).all() and (pixels<=np.asarray(view["shape"][::-1])-.499999).all(),"Crop excludes a frontier or robot")
    if decision:
        for candidate in decision["candidates"]:
            check(any(np.allclose(candidate["xy"],p,rtol=0,atol=1.e-6) for p in points),
                  "Ranked candidate absent from raw map")


def audit(folder, task, record, mask, *, native=False, old=None):
    import numpy as np
    from scipy.spatial import cKDTree

    for file, sha in record["sha"].items():
        verified(folder/file,sha)
    nav = load(folder/"navigation.json")
    trace, score = nav["trace"], nav["score"]
    check(score["termination"] == record["termination"] and score["termination"] != "incomplete","Termination")
    check(all(d["current_dbm"] is None and d["promoted_index"] is None for d in nav["decisions"]), "Signal leak")
    check(trace["labeled_frames"] == trace["observed_rssi_samples"] == trace["observed_rssi_missing"] == 0, "GT leak")
    actions = trace["actions"]
    n = len(actions)
    with np.load(folder/"history.npz") as packet:
        poses, received, rssi = packet["pose"], packet["received"], packet["rssi"]
        check(packet["actions"].tolist() == actions and len(poses) == len(received) == n, "History length")
        check((np.isfinite(rssi) == received).all(), "Missing reading")
        check(not packet["csi"][~received].any(), "CSI under missing packet")
    scene, floor = task["scene"], task["floor"]
    geom = load(BASE/"radio02"/(scene+".geometry.json"))
    item = next(t for t in geom["tasks"] if t["source_row"] == task["row"])
    # Inverse coordinate check using quaternion components directly.
    # Source rotations are decimal-rounded. A non-unit quaternion would scale long routes.
    q = np.asarray(item["start_rotation"],dtype=float)
    _, y, _, w = q / np.linalg.norm(q)
    c, s = 1-2*y*y, 2*y*w
    rotation = np.array([[-s,-c],[-c,s]])
    xyz = np.array(trace["positions"])[:-1,[0,2]]
    moved = np.linalg.norm(np.diff(np.array(trace["positions"])[:,[0,2]],axis=0),axis=1)
    ahead = np.array(actions) == "move_forward"
    stalled = ahead & (moved < .001)
    partial = ahead & (moved >= .001) & (moved < .249)
    drift = np.linalg.norm((xyz-xyz[0]) @ rotation - poses[:,:2], axis=1)
    decisions = {d["step"]:d for d in nav["decisions"]}
    if native:
        check(drift.max() < .001, "Native pose mismatch")
        for step,decision in decisions.items():
            if "robot_xy" in decision:
                check(np.allclose(poses[step,:2],decision["robot_xy"],rtol=0,atol=1.e-6),"Ranker pose")
    else:
        corrected = stall_diagnostic(poses,stalled,(xyz-xyz[0]) @ rotation)
    identical = None
    if old is not None:
        previous = load(verified(old/"navigation.json",load(old/"done.json")["sha"]["navigation.json"]))
        identical = (previous["trace"]["actions"] == actions and
                     np.allclose(previous["trace"]["positions"],trace["positions"],rtol=0,atol=.001))
    if native:
        # Offline counterfactual only: same query and packet prefix, change the pose assigned to packets.
        from objectnav_robot_ap import action_odometry
        commanded = np.array(list(action_odometry(actions[:-1])))
    with np.load(verified(BASE/"radio02"/f"{scene}.{floor}.npz",mask["channel_sha"])) as field:
        tree = cKDTree(field["xyz"][:,[0,2]])
        cell = tree.query(xyz)[1]
        check(np.array_equal(field["measured"][cell],rssi,equal_nan=True), "Physical reading mismatch")
        clean = field["clean"]
        check(np.array_equal(field["receipt"][cell].astype(bool),received), "Packet status mismatch")
        unknown = ~np.isfinite(clean[cell])
        check(not received[unknown].any(),"Unknown cells must not deliver packets")
    with np.load(verified(PACKAGE/mask["file"],mask["sha"])) as masks:
        check(np.array_equal(masks["fit"],np.isfinite(clean)),"Invalid train targets")
    labels = {(i,j):(reason,value) for i,j,reason,value,_ in load(folder/"labels.json")}
    unique = set()
    metrics = Counter(episodes=1,decisions=len(nav["decisions"]),actions=n,
                      received=int(received.sum()),missing=int((~received).sum()),
                      receiver_unknown=int(unknown.sum()),below_rx=int((~received & ~unknown).sum()),
                      forward=int(ahead.sum()),stalled=int(stalled.sum()),partial=int(partial.sum()),
                      collisions=trace["collisions"],drift_over_20cm=int((drift>.2).sum()))
    with gzip.open(folder/"robot.maps.gz","rt") as f:
        for line in f:
            i,xy,view = json.loads(line)
            check(np.allclose(poses[i,:2],xy), "Wrong pose")
            if native:
                verify_native(view,poses[i],decisions.get(i))
                if i in decisions:
                    metrics["ranked_checked"] += len(decisions[i]["candidates"])
            state = np.frombuffer(base64.b64decode(view["state_b64"]),dtype=np.uint8).reshape(view["shape"])
            check(state.max() <= 2 and (state == 1).sum() == view["known_free"]
                  and (state == 2).sum() == view["known_obstacle"],"Map mask")
            for j,point in enumerate(view["frontier_xy"]):
                reason, value = labels.pop((i,j))
                metrics[reason] += 1
                metrics["raw"] += 1
                check((reason == "warmup") == (i < WARMUP) and (value is None) == (reason != "usable"),"Label leak")
                if value is None:
                    continue
                d, k = tree.query(xyz[0] + point @ rotation.T)
                check(abs(clean[k]-value)<1.e-4,"Wrong label")
                key = tuple(np.rint(np.array(point)/.2))
                first = key not in unique
                unique.add(key)
                if first:
                    metrics["unique_severe"] += int(value < -75)
                metrics["over_15cm"] += int(d>.15)
                if not native:
                    metrics["after_stall_check"] += int(corrected[i]>.2)
                metrics["drift_candidates"] += int(drift[i]>.2)
                if drift[i] > .2:
                    metrics["drift_severe"] += int(value < -75)
                metrics["severe"] += int(value < -75)
                prefix = np.flatnonzero(received[:i+1])[::-1]
                if len(prefix):
                    p = prefix[np.linalg.norm(poses[prefix,:2]-point,axis=1).argmin()]
                    if native:
                        j_old = prefix[np.linalg.norm(commanded[prefix,:2]-point,axis=1).argmin()]
                        metrics["command_hit3"] += int(abs(value-rssi[j_old]) <= 3)
                        metrics["command_hit5"] += int(abs(value-rssi[j_old]) <= 5)
                        metrics["command_miss"] += int(value < -75 <= rssi[j_old])
                        metrics["command_false_alarm"] += int(rssi[j_old] < -75 <= value)
                        if first:
                            for tag,t in (("unique_command_",j_old),("unique_",p)):
                                metrics[tag+"hit3"] += int(abs(value-rssi[t]) <= 3)
                                metrics[tag+"hit5"] += int(abs(value-rssi[t]) <= 5)
                                metrics[tag+"miss"] += int(value < -75 <= rssi[t])
                                metrics[tag+"false_alarm"] += int(rssi[t] < -75 <= value)
                    err = abs(value-rssi[p])
                    metrics["hit3"] += int(err <= 3)
                    metrics["hit5"] += int(err <= 5)
                    metrics["miss"] += int(value < -75 <= rssi[p])
                    if drift[i] > .2:
                        metrics["drift_miss"] += int(value < -75 <= rssi[p])
                    metrics["false_alarm"] += int(rssi[p] < -75 <= value)
                else:
                    if first:
                        metrics["unique_abstain"] += 1
                        metrics["unique_severe_abstain"] += int(value < -75)
                    metrics["abstain"] += 1
                    metrics["severe_abstain"] += int(value < -75)
    check(not labels and all(metrics[k] == record["counts"].get(k,0) for k in
          ("raw","usable","off_mesh","unknown","warmup","severe","miss","received","missing","receiver_unknown","abstain")), "Count mismatch")
    metrics["unique_round"] = len(unique)
    return dict(counts=metrics,max_drift_m=float(drift.max()),same_trajectory=identical,
                after_stall_max_m=None if native else float(corrected.max()),termination=score["termination"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("batch",type=Path)
    p.add_argument("limit",type=int)
    p.add_argument("--prior",type=Path)
    args = p.parse_args()
    path = args.batch/"manifest.json"
    manifest, sha = load(path),digest(path)
    check(0 < args.limit <= len(manifest["tasks"]) and manifest["index"] == INDEX,"Batch limit")
    native = manifest.get("map_source") == MAP_SOURCE
    if args.prior:
        prior = load(args.prior/"manifest.json")
        prior_sha = digest(args.prior/"manifest.json")
        check(native and all(manifest[key] == prior[key] for key in
              ("profile","model","index","tasks","reference","warmup")), "Different experiment inputs")
    idx = load(verified(PACKAGE/"index.json",INDEX))
    refs = {(t["scene"],t["row"]):(t["partition"],t["floor"],t["category"]) for t in references("train")}
    summary, terms, rows = Counter(), Counter(), []
    for i,task in enumerate(manifest["tasks"][:args.limit]):
        folder = args.batch/"tasks"/f"{i:05d}"
        check(refs[task["scene"],task["row"]] == ("train",task["floor"],task["category"]), "Reference mismatch")
        record = load(folder/"done.json")
        check(record["task"] == task and record["manifest"] == sha and i == record["index"], "Task mismatch")
        old = args.prior/"tasks"/folder.name if args.prior else None
        if old is not None:
            before = load(old/"done.json")
            check(before["task"] == task and before["manifest"] == prior_sha, "Wrong comparison")
        row = audit(folder,task,record,idx["masks"][task["scene"]+"/"+task["floor"]],native=native,old=old)
        rows.append(dict(row,index=i,scene=task["scene"]))
        summary.update(row["counts"])
        terms[row["termination"]] += 1
    print(json.dumps(dict(manifest=sha,termination=terms,total=summary,rows=rows),allow_nan=False))


if __name__ == "__main__":
    main()
