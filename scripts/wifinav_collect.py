"""Collect Train-only VLFM NoSignal trajectories, robot prefixes and isolated radio labels."""
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

from wifinav_v2_train import ROOT, PROFILE, load, save, digest, commit, inputs

BASE = ROOT / "runtime/diagnostics/wifinav_v2_train10000_20261212"
PACKAGE = BASE / "package03"
INDEX = "9795b71f1692bb309d60b5772e23757e321de3cb4626c0582d21763d521d99ff"
REF = ROOT / "configs/benchmark/wifinav_v2_references.json"
SEED = "wifi-v2-vlfm-train-01"
WARMUP = 20
MAP_SOURCE = "vlfm_native_xy_v1"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verified(path, expected):
    check(digest(path) == expected, f"Changed input {path}")
    return path


def schedule(rows, exclusions):
    """One task per scene per round, without inspecting outcomes or radio quality."""
    groups = defaultdict(list)
    seen = set()
    for item in rows:
        key = (item["scene"], item["row"])
        check(item["partition"] == "train" and key not in seen, key)
        seen.add(key)
        if key[0] not in exclusions:
            groups[key[0]].append(item)
    def order(r):
        return sha256(f"{SEED}/{r['scene']}/{r['row']}".encode()).hexdigest()
    rounds = defaultdict(list)
    for group in groups.values():
        for i, item in enumerate(sorted(group, key=order)):
            rounds[i].append(item)
    return [r for i in sorted(rounds) for r in sorted(rounds[i], key=order)]


def freeze(out):
    from objectnav_vlfm_baseline import VLFM
    idx = load(verified(PACKAGE/"index.json", INDEX))
    manifest = load(verified(BASE/"audit03/manifest.json", idx["manifest"]))
    ref = load(REF)["train"]
    verified(ROOT/ref["root"]/"manifest.json", ref["manifest"])
    source = verified(PACKAGE/"train.jsonl", idx["files"]["train.jsonl"])
    train = schedule(map(json.loads, source.read_text().splitlines()), manifest["signal_label_exclusions"])
    check(len(train) == 7432 and len({r["scene"] for r in train}) == 109, "Unexpected train split")
    rev = commit()
    subprocess.run(["git","diff","--exit-code",rev,"--","scripts","src","configs"],check=True)
    record = dict(map_source=MAP_SOURCE, commit=rev, seed=SEED, index=INDEX, reference=ref, profile=digest(PROFILE),
                  model=VLFM.metadata(load(PROFILE)["camera"]), warmup=WARMUP, tasks=train[:5000])
    path = out/"manifest.json"
    if path.exists():
        previous = load(path)
        subprocess.run(["git","diff","--exit-code",previous["commit"],"--","scripts","src","configs"],check=True)
        check(previous == dict(record, commit=previous["commit"]), "Batch settings changed")
    else:
        (out/"tasks").mkdir()
        save(path, record)
    print("Manifest", digest(path), flush=True)


def classify(step, navigable, valid):
    if step < WARMUP:
        return "warmup"
    if not navigable:
        return "off_mesh"
    return "usable" if valid else "unknown"


def nearest(pose, signal, step, point):
    received = [i for i in range(step+1) if math.isfinite(signal[i])]
    if not received:
        return None
    i = min(received, key=lambda t: (math.dist(pose[t][:2], point), -t))
    return float(signal[i])


def export_native(folder, samples, trace, task, geometry, finder):
    """Persist the real policy inputs. Only this offline evaluator uses world coordinates."""
    import numpy as np
    from objectnav_vlfm_baseline import NATIVE_STRIDE
    from audit_objectnav_robot_ap import basis
    positions = np.asarray(trace["positions"][:-1])[:,[0,2]]
    check(len(samples) == len(positions) == len(trace["actions"]), "Missing native observations")
    q = task["start_rotation"]
    transform = basis(2*math.atan2(q[1],q[3]))
    height = geometry["floors"][task["floor"]]["y"]
    tol = geometry["config"]["floor_tolerance_m"]
    checks, poses = [], []
    with gzip.open(folder/"robot.maps.gz","xt") as frames:
        for i,(step,pose,view) in enumerate(samples):
            check(step == i and (view is None) == bool(step % NATIVE_STRIDE), "Invalid native frame")
            poses.append(pose)
            if view is None:
                continue
            frames.write(json.dumps([step,pose[:2],view],allow_nan=False,separators=(",",":"))+"\n")
            for j,point in enumerate(view["frontier_xy"]):
                x,z = positions[0] + point @ transform
                xyz = [float(x),height,float(z)]
                checks.append([step,j,xyz,bool(finder.is_navigable(np.array(xyz),tol))])
    drift = np.linalg.norm((positions-positions[0]) @ transform.T - np.array(poses)[:,:2],axis=1)
    check(max(drift) < .001, "VLFM pose and physical position differ by at least 1 mm")
    save(folder/"robot.eval.json", dict(checks=checks,max_drift=float(max(drift)),last=len(poses)-1))
    return poses


def label(folder, trace, task, field, mask, poses):
    import numpy as np
    from scipy.spatial import cKDTree
    from objectnav_vlfm_baseline import NATIVE_STRIDE
    from audit_objectnav_robot_ap import basis
    positions = np.array(trace["positions"][:-1])[:, [0,2]]
    angle = 2 * math.atan2(task["start_rotation"][1], task["start_rotation"][3])
    transform = basis(angle)
    tree = cKDTree(field["xyz"][:, [0,2]])
    dist, cells = tree.query(positions)
    valid, fit = mask["valid"], mask["fit"]
    clean = field["clean"]
    check(np.array_equal(valid, fit) and np.array_equal(valid, np.isfinite(clean)), "Invalid train mask")
    readings = field["measured"][cells]
    received = field["receipt"][cells].astype(bool)
    csi = field["csi"][cells]
    check(np.array_equal(received, np.isfinite(readings)) and not csi[~received].any(), "Packet mismatch")
    if received.any():
        power = 15 + 10*np.log10(np.mean(abs(csi[received])**2,axis=(1,2)))
        check(np.allclose(power, readings[received], rtol=0, atol=.0001), "CSI/RSSI mismatch")
    np.savez_compressed(folder/"history.npz", pose=poses, received=received, rssi=readings, csi=csi,
                        actions=trace["actions"])
    audit = load(folder/"robot.eval.json")
    counts = Counter(actions=len(poses), received=int(received.sum()), missing=int((~received).sum()),
                     receiver_unknown=int((~valid[cells]).sum()), collisions=trace["collisions"])
    checks = {(i,j):(xyz,ok) for i,j,xyz,ok in audit["checks"]}
    labels, unique = [], set()
    with gzip.open(folder/"robot.maps.gz","rt") as frames:
        for line in frames:
            step, xy, view = json.loads(line)
            check(step == counts["frames"]*NATIVE_STRIDE and math.dist(xy,poses[step][:2]) < 1e-6, "Frame drift")
            counts["frames"] += 1
            for j,point in enumerate(view["frontier_xy"]):
                xyz, ok = checks.pop((step,j))
                query = np.array(xyz)[[0,2]]
                check(np.linalg.norm((query-positions[0]) @ transform.T-point) < 1e-5, "Frame mismatch")
                distance, cell = tree.query(query)
                reason = classify(step,ok,fit[cell])
                counts["raw"] += 1
                counts[reason] += 1
                truth = None
                if reason == "usable":
                    truth = float(clean[cell])
                    unique.add(tuple(np.rint(np.asarray(point)/.2).astype(int)))
                    estimate = nearest(poses,readings,step,point)
                    if estimate is None:
                        counts["abstain"] += 1
                    if truth < -75:
                        counts["severe"] += 1
                        if estimate is None:
                            counts["severe_abstain"] += 1
                        elif estimate >= -75:
                            counts["miss"] += 1
                labels.append([step,j,reason,truth,float(distance)])
    check(not checks and counts["frames"] == math.ceil(len(poses)/NATIVE_STRIDE), "Missing frames")
    save(folder/"labels.json", labels)
    counts["unique"] = len(unique)
    return dict(counts=counts,max_drift=audit["max_drift"], max_sample_m=float(max(dist)))


def train_spawn(geometry):
    """Use the same audited horizontal projection limit as score_wifinav_v2."""
    cfg = geometry["config"]
    check(geometry["split"] == "train" and cfg["scope"] == "v2_train10000"
          and "navmesh" in geometry and cfg.get("start_snap_max_xz_m", .05) == .05,
          "Expected the frozen v2 Train start protocol")
    return {**geometry, "config": {**cfg, "start_snap_max_xz_m": .05}}


def collect(folder, row, meta, idx, scene):
    import numpy as np
    from run_objectnav_eval import simulator, execute
    from objectnav_floor_protocol import prepare
    from objectnav_vlfm_baseline import VLFM
    name, floor = row["scene"], row["floor"]
    rel = f"radio02/{name}.geometry.json"
    g = load(verified(BASE/rel, scene["files"][rel]))
    s, shard, asset = inputs(g["source_ref"])
    check(s == name and g["split"] == "train" and scene["partition"] == "train", "Split mismatch")
    task = next(t for t in g["tasks"] if t["source_row"] == row["row"])
    check((task["floor"],task["category"],str(task["source_episode_id"])) ==
          (floor,row["category"],row["episode"]), "Wrong source row")
    for f in (shard, asset):
        verified(f,g["source_sha256"][str(f.relative_to(ROOT))])
    with gzip.open(shard) as handle:
        src = json.load(handle)
    profile = load(verified(PROFILE,meta["profile"]))
    check(VLFM.metadata(profile["camera"]) == meta["model"], "Policy mismatch")
    with simulator(g,render=True,gpu_device=0,rgbd=True,profile=profile) as sim:
        ep, rules, views, bounds = prepare(sim.pathfinder,train_spawn(g),src,task,action_budget=profile["max_actions"])
        del src
        policy = VLFM(profile["camera"],rssi_diagnostics=True,capture_native=True)
        try:
            trace = execute(sim,ep,rules,task,policy=policy,trace_target=True)
        finally:
            policy.close()
        score = rules.score(ep["start_position"],views,bounds,trace)
        check(score["termination"] != "incomplete" and not any(trace[k] for k in
              ("labeled_frames","observed_rssi_samples","observed_rssi_missing")), "NoSignal audit")
        save(folder/"navigation.json",dict(trace=trace,score=score,decisions=policy.radio_decisions))
        poses = export_native(folder,policy.native_samples,trace,task,g,sim.pathfinder)
    m = idx["masks"][name+"/"+floor]
    check(not m["exclusion"] and m["partition"] == "train", "Excluded floor")
    with np.load(verified(BASE/f"radio02/{name}.{floor}.npz",m["channel_sha"])) as radio, \
         np.load(verified(PACKAGE/m["file"],m["sha"])) as mask:
        stats = label(folder,trace,task,radio,mask,poses)
    return dict(stats,termination=score["termination"],sha={p.name:digest(p) for p in folder.iterdir()})


def main():
    mode, root, n, *shard = sys.argv[1:]
    n, out = int(n), Path(root)
    check(0 < n <= 5000 and (ROOT/"runtime/diagnostics") in out.resolve().parents, "Batch bounds")
    if mode == "freeze":
        freeze(out)
        return
    path = out/"manifest.json"
    meta, sha = load(path), digest(path)
    if mode == "worker":
        check(meta.get("map_source") == MAP_SOURCE, "Start a new batch for the native map")
    idx = load(verified(PACKAGE/"index.json",meta["index"]))
    scenes = {v["scene"]:v for v in load(verified(BASE/"audit03/manifest.json",idx["manifest"]))["scenes"]}
    counts, ends = Counter(), Counter()
    check(mode in ("status","worker"),mode)
    for i,row in enumerate(meta["tasks"][:n]):
        if mode == "worker" and i % int(shard[1]) != int(shard[0]):
            continue
        dest = out/"tasks"/f"{i:05d}"
        if mode == "worker" and not dest.exists():
            tmp = Path(tempfile.mkdtemp(prefix=f"attempt-{i:05d}-",dir=out))
            print("Beginning",i,row,flush=True)
            result = collect(tmp,row,meta,idx,scenes[row["scene"]])
            save(tmp/"done.json",dict(result,manifest=sha,index=i,task=row))
            tmp.rename(dest)
            print("Complete",i,result["termination"],result["counts"],flush=True)
        if dest.exists():
            done = load(dest/"done.json")
            check((done["manifest"],done["index"],done["task"]) == (sha,i,row), "Mixed batch")
            for f,h in done["sha"].items():
                verified(dest/f,h)
            counts.update(done["counts"])
            ends[done["termination"]] += 1
    if mode == "status":
        print(json.dumps(dict(completed=sum(ends.values()),target=n,termination=ends,counts=counts)))
        sys.exit(int(sum(ends.values()) != n))


if __name__ == "__main__":
    main()
