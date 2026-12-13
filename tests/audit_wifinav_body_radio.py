"""Paired offline checks for orientation, labels, training weights and AP localization."""
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
import math
from pathlib import Path
import sys

import numpy as np
from wifinav_collect import BASE, ROOT, check, commit, digest, load, verified
from wifinav_body_radio import VERSION, offsets
from wifinav_native_inputs import native_frames, csi_prefix, training_targets
from audit_objectnav_robot_ap import basis, predict, metrics
from objectnav_robot_ap import array_offsets, WAVELENGTH


def estimate(folder, n):
    with np.load(folder/"history.npz") as pack:
        poses = pack["pose"]
    obs = {step: packet for step, _, packet in csi_prefix(folder,n-1)}
    steps = {s for s in (25,50,n-1) if s < n}
    timeline = predict(poses,obs,steps)
    return {r["step"]:r for r in timeline if r["step"] in steps}


def compare(job):
    source, dst, task, sha = job
    done = load(dst/"done.json")
    check(done["manifest"]==sha and done["task"]==task, "Mixed output")
    for file,pin in done["sha"].items():
        verified(dst/file,pin)
    for file in ("robot.maps.gz","navigation.json","robot.eval.json"):
        check(digest(dst/file)==digest(source/file), "Navigation changed")
    with np.load(source/"history.npz") as old, np.load(dst/"history.npz") as new:
        for key in ("actions","pose"):
            check(np.array_equal(old[key],new[key]), "Pose or action changed")
        pose, csi, received, radio = (new[k] for k in ("pose","csi","received","rssi"))
        before, prior, fixed = (old[k] for k in ("received","rssi","csi"))
    ev = load(dst/"radio.eval.json")
    raw = np.asarray(ev["clean"],float)
    check(np.array_equal(raw>=-84,received) and np.array_equal(np.isfinite(radio),received)
          and not csi[~received].any(), "Wrong packet gate")
    dbm = 15+10*np.log10(np.mean(abs(csi[received].astype(complex))**2,axis=(1,2)))
    delta = np.max(np.abs(dbm-radio[received]),initial=0.)
    check(delta<1e-4 and ev["control_max_db"]<.01,"Power error")
    turn = (np.abs(np.angle(np.exp(1j*np.diff(pose[:,2]))))>.1)&(np.linalg.norm(np.diff(pose[:,:2],axis=0),axis=1)<1e-5)
    counts = Counter(states=len(pose),cells=ev["cells"],rx_old=int(before.sum()),rx=int(received.sum()),
                     gained=int((~before&received).sum()),lost=int((before&~received).sum()),
                     unknown=int(np.isnan(raw).sum()),below=int((raw<-84).sum()),
                     exact_rx=len(ev["exact_receivers"]),exact_labels=len(ev["target_changes"]))
    common = before&received
    for name,mask,channels in (("old",before,fixed),("new",received,csi),("common",common,csi)):
        active = turn&mask[1:]&mask[:-1]
        counts["turn_"+name] = int(active.sum())
        counts["same_"+name] = int(np.all(channels[1:]==channels[:-1],axis=(1,2))[active].sum())
    targets = training_targets(dst)
    old_labels = {(s,j):(reason,v,dist) for s,j,reason,v,dist in load(source/"labels.json")}
    changes = {(s,j):v for s,j,_,_,v in ev["target_changes"]}
    for s,j,reason,v,d in load(dst/"labels.json"):
        previous = old_labels.pop((s,j))
        if (s,j) in changes:
            check(v==changes[s,j] and d==0. and reason==("unknown" if v is None else "usable"),"Bad replacement")
        else:
            check((reason,v,d)==previous,"Unexpected new label")
    check(not old_labels,"Lost labels")
    groups = defaultdict(list)
    for s, _, view, hist in native_frames(dst):
        check(len(hist)==s+1,"Future reading")
        for j,point in enumerate(view["frontier_xy"]):
            if (s,j) not in targets:
                continue
            truth,w = targets.pop((s,j))
            check(s>=20,"Warmup leak")
            key = tuple(np.rint(np.asarray(point)/.2))
            if not groups[key]:
                counts["unique"]+=1
                counts["weak"]+=int(truth < -75)
                for prefix,r in (("old",prior),("new",radio)):
                    ids = np.flatnonzero(np.isfinite(r[:s+1]))[::-1]
                    if len(ids):
                        val = r[ids[np.linalg.norm(pose[ids,:2]-point,axis=1).argmin()]]
                        counts[prefix+"_3"]+=int(abs(val-truth)<=3)
                        counts[prefix+"_5"]+=int(abs(val-truth)<=5)
                        counts[prefix+"_miss"]+=int(truth < -75 <= val)
                        counts[prefix+"_false"]+=int(val < -75 <= truth)
                    else:
                        counts[prefix+"_skip"]+=1
                        counts[prefix+"_weak_skip"]+=int(truth < -75)
            groups[key].append(w)
            counts["usable"]+=1
    check(not targets and len(groups)==ev["unique"],"Incomplete training targets")
    for ws in groups.values():
        check(np.allclose(ws,1/len(ws)) and math.isclose(sum(ws),1.), "Unequal per-location loss")
    # Only the scoring step below has access to the transmitter and world transform.
    ap = {k: estimate(f,len(pose)) for k,f in (("fixed",source),("body",dst))}
    geom = load(BASE/"radio02"/(task["scene"]+".geometry.json"))
    obj, = [g for g in geom["tasks"] if g["source_row"]==task["row"]]
    _, y, _, w = obj["start_rotation"]
    a = 2*math.atan2(y,w)
    transform = basis(a)
    world_array = transform @ np.diag([1.,-1.])
    for yaw in pose[:,2]:
        check(np.allclose(array_offsets(yaw)@world_array,offsets(a+yaw,WAVELENGTH),atol=1e-10,rtol=0),
              "Array coordinate mismatch")
    start = np.asarray(load(source/"navigation.json")["trace"]["positions"][0])[[0,2]]
    tx = np.array(geom["floors"][task["floor"]]["candidates"][0]["xyz"])[[0,2]]
    for values in ap.values():
        for r in values.values():
            xy = r["xy_m"]
            r["error_m"] = None if xy is None else math.dist(start+np.asarray(xy)@transform, tx)
    return dict(scene=task["scene"],counts=counts,max_power_error=float(delta),max_control_db=ev["control_max_db"],
                largest_group=max(map(len,groups.values()),default=0),ap=ap)


def main(folder):
    meta = load(folder/"manifest.json")
    check(meta["radio"]==VERSION,"Not a body-frame batch")
    src = ROOT/meta["source"]
    verified(src/"manifest.json",meta["source_sha"])
    sha = digest(folder/"manifest.json")
    jobs = [(src/"tasks"/f"{i:05d}",folder/"tasks"/f"{i:05d}",task,sha) for i,task in enumerate(meta["tasks"])]
    with ProcessPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(compare,jobs))
    totals = Counter()
    for r in rows:
        totals.update(r["counts"])
    summary = {}
    for name in ("fixed","body"):
        cases = [r["ap"][name] for r in rows]
        summary[name] = {}
        for t in (25,50,"last"):
            sel = [c[max(c) if t=="last" else t] for c in cases if t=="last" or t in c]
            summary[name][str(t)] = dict(**metrics([r["error_m"] for r in sel]),
                                         status=Counter(r["status"] for r in sel))
    print(json.dumps(dict(commit=commit(),manifest=sha,counts=totals,summary=summary,rows=rows),allow_nan=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
