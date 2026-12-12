"""Read-only crosschecks of a VLFM Train collection, including odometry and packet gaps."""
import argparse
import base64
from collections import Counter
import gzip
import json
from pathlib import Path

from wifinav_collect import check, load, digest, verified, WARMUP, BASE, PACKAGE, INDEX
from wifinav_v2_references import references


def stall_diagnostic(poses, stalled, physical):
    """Oracle only: ignore zero-displacement commands, retaining every other step."""
    import numpy as np
    deltas = np.diff(poses[:,:2], axis=0)
    deltas[stalled[:-1]] = 0.
    corrected = np.vstack((poses[:1,:2], poses[:1,:2]+np.cumsum(deltas,axis=0)))
    return np.linalg.norm(corrected-physical,axis=1)


def audit(folder, task, record, mask):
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
    _, y, _, w = item["start_rotation"]
    c, s = 1-2*y*y, 2*y*w
    rotation = np.array([[-s,-c],[-c,s]])
    xyz = np.array(trace["positions"])[:-1,[0,2]]
    moved = np.linalg.norm(np.diff(np.array(trace["positions"])[:,[0,2]],axis=0),axis=1)
    ahead = np.array(actions) == "move_forward"
    stalled = ahead & (moved < .001)
    partial = ahead & (moved >= .001) & (moved < .249)
    drift = np.linalg.norm((xyz-xyz[0]) @ rotation - poses[:,:2], axis=1)
    corrected = stall_diagnostic(poses,stalled,(xyz-xyz[0]) @ rotation)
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
                unique.add(tuple(np.rint(np.array(point)/.2)))
                metrics["over_15cm"] += int(d>.15)
                metrics["after_stall_check"] += int(corrected[i]>.2)
                metrics["drift_candidates"] += int(drift[i]>.2)
                if drift[i] > .2:
                    metrics["drift_severe"] += int(value < -75)
                metrics["severe"] += int(value < -75)
                prefix = np.flatnonzero(received[:i+1])[::-1]
                if len(prefix):
                    p = prefix[np.linalg.norm(poses[prefix,:2]-point,axis=1).argmin()]
                    err = abs(value-rssi[p])
                    metrics["hit3"] += int(err <= 3)
                    metrics["hit5"] += int(err <= 5)
                    metrics["miss"] += int(value < -75 <= rssi[p])
                    if drift[i] > .2:
                        metrics["drift_miss"] += int(value < -75 <= rssi[p])
                    metrics["false_alarm"] += int(rssi[p] < -75 <= value)
                else:
                    metrics["abstain"] += 1
                    metrics["severe_abstain"] += int(value < -75)
    check(not labels and all(metrics[k] == record["counts"].get(k,0) for k in
          ("raw","usable","off_mesh","unknown","warmup","severe","miss","received","missing","receiver_unknown","abstain")), "Count mismatch")
    metrics["unique_round"] = len(unique)
    return dict(counts=metrics,max_drift_m=float(drift.max()),after_stall_max_m=float(corrected.max()),termination=score["termination"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("batch",type=Path)
    p.add_argument("limit",type=int)
    args = p.parse_args()
    path = args.batch/"manifest.json"
    manifest, sha = load(path),digest(path)
    check(0 < args.limit <= len(manifest["tasks"]) and manifest["index"] == INDEX,"Batch limit")
    idx = load(verified(PACKAGE/"index.json",INDEX))
    refs = {(t["scene"],t["row"]):(t["partition"],t["floor"],t["category"]) for t in references("train")}
    summary, terms, rows = Counter(), Counter(), []
    for i,task in enumerate(manifest["tasks"][:args.limit]):
        folder = args.batch/"tasks"/f"{i:05d}"
        check(refs[task["scene"],task["row"]] == ("train",task["floor"],task["category"]), "Reference mismatch")
        record = load(folder/"done.json")
        check(record["task"] == task and record["manifest"] == sha and i == record["index"], "Task mismatch")
        row = audit(folder,task,record,idx["masks"][task["scene"]+"/"+task["floor"]])
        rows.append(dict(row,index=i,scene=task["scene"]))
        summary.update(row["counts"])
        terms[row["termination"]] += 1
    print(json.dumps(dict(manifest=sha,termination=terms,total=summary,rows=rows),allow_nan=False))


if __name__ == "__main__":
    main()
