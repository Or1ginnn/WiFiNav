"""Postprocess a frozen native VLFM Train batch. Only the simulator sees geometry and AP."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import math
import multiprocessing
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import numpy as np

from wifinav_collect import BASE, PACKAGE, INDEX, MAP_SOURCE, ROOT, load, save, digest, verified, check, commit
from wifinav_native_inputs import native_frames

VERSION = "body_array_v1"


def offsets(yaw, wavelength):
    # Sionna horizontal axes are Habitat X and -Z. Antenna index = (right, forward).
    c, s = math.cos(yaw), math.sin(yaw)
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])
    return (sides @ np.array([[c,s],[-s,c]])) * (wavelength/4.)


def channel(parts, yaw, wavelength):
    directions, taps, noise = parts
    phase = np.exp(2j*np.pi/wavelength * (offsets(yaw, wavelength) @ directions.T))
    clean = phase @ taps
    watts = np.mean(abs(clean)**2)
    dbm = 15 + 10*math.log10(watts) if watts else None
    if dbm is None or dbm < -84:
        return dbm, None, None
    packet = clean + noise
    return dbm, 15 + 10*math.log10(np.mean(abs(packet)**2)), packet


def weights(keys):
    """Offline per-episode loss weights, never feed counts to a prediction."""
    counts = Counter(keys)
    return [1./counts[k] for k in keys]


def correct_labels(source, dest, flagged, direct):
    keys, rows, evidence = [], [], []
    labels = {(i,j):(reason,v,d) for i,j,reason,v,d in load(source/"labels.json")}
    for i, _, view, _ in native_frames(source):
        for j, point in enumerate(view["frontier_xy"]):
            reason, value, distance = labels.pop((i,j))
            if (i,j) in flagged:
                check(reason in ("unknown","usable"), "Ineligible resample")
                corrected = direct[flagged[i,j]][0]
                evidence.append([i,j,value,distance,corrected])
                reason, value, distance = ("unknown" if corrected is None else "usable"), corrected, 0.
            rows.append([i,j,reason,value,distance])
            if reason == "usable":
                keys.append(tuple(np.rint(np.asarray(point)/.2).astype(int)))
    check(not labels, "Unmatched labels")
    save(dest/"labels.json", rows)
    ids = [(i,j) for i,j,reason,_,_ in rows if reason == "usable"]
    save(dest/"weights.json", [[i,j,w] for (i,j),w in zip(ids, weights(keys), strict=True)])
    return evidence, len(set(keys))


def replay(job):
    from scipy.spatial import cKDTree
    from audit_objectnav_ap_receiver import make_scene, WAVELENGTH
    from wifinav_v2_rebuild import BATCH, solve
    src, out, i, spec, mask, geometry_sha, flags = job
    name = f"{i:05d}"
    source = src/"tasks"/name
    scene, floor = spec["scene"], spec["floor"]
    geom = load(verified(BASE/"radio02"/(scene+".geometry.json"),geometry_sha))
    task, = [t for t in geom["tasks"] if t["source_row"] == spec["row"]]
    check(task["floor"] == floor and spec["partition"] == "train", "Wrong floor or split")
    _, qy, _, qw = task["start_rotation"]
    initial = 2*math.atan2(qy,qw)
    xyz = np.asarray(load(source/"navigation.json")["trace"]["positions"][:-1])
    with np.load(source/"history.npz") as old:
        pose, actions = old["pose"], old["actions"]
    with np.load(verified(BASE/"radio02"/f"{scene}.{floor}.npz",mask["channel_sha"])) as field:
        grid, clean, measured, original = (field[k] for k in ("xyz","clean","measured","csi"))
    _, ids = cKDTree(grid[:,[0,2]]).query(xyz[:,[0,2]])
    checks = {(a,b):q for a,b,q,_ in load(source/"robot.eval.json")["checks"]}
    points, replace, targets = {}, {}, {}
    for flag in flags:
        step, j = flag["step"], flag["index"]
        q = tuple(xyz[step] if j is None else checks[step,j])
        key = points.setdefault(q,len(points))
        if j is None:
            replace[step] = key
        else:
            targets[step,j] = key
    n = len(pose)
    signal = np.full(n,np.nan)
    raw = np.full(n,np.nan)
    csi = np.zeros((n,4,64),np.complex64)
    check(len(pose)==len(xyz)==len(actions), "Missing observations")
    history, parts, direct = [], {}, []
    fixed_errors = []
    with TemporaryDirectory(dir=out) as scratch:
        world, structure = make_scene(geom,Path(scratch))
        # Original block boundaries, seeds and synthetic noise. Re-trace visited blocks only.
        visited = set(map(int,ids))
        for start in sorted({idx//BATCH*BATCH for idx in visited}):
            rays = []
            batch = solve(world,structure,geom,floor,grid[start:start+BATCH],start,6,history,components=rays)
            for j,(dbm,rssi,packet) in enumerate(batch):
                idx = start+j
                if idx not in visited:
                    continue
                check((dbm is None)==np.isnan(clean[idx]) and (rssi is None)==np.isnan(measured[idx]),
                      f"Changed fixed control at {scene}/{idx}")
                if dbm is not None:
                    fixed_errors.append(abs(dbm-clean[idx]))
                if packet is not None:
                    fixed_errors.append(abs(rssi-measured[idx]))
                    check(np.allclose(packet,original[idx],atol=1.e-10,rtol=1.e-4), "Control phase changed")
                parts[idx] = rays[j]
        check(max(fixed_errors,default=0.) < .01, "Frozen field mismatch")
        extra = []
        for j in range(0,len(points),BATCH):
            start = ((len(grid)+127)//128)*128+j
            direct.extend(solve(world,structure,geom,floor,np.array(list(points)[j:j+BATCH]),
                                start,6,history,components=extra))
        for t,idx in enumerate(ids):
            item = extra[replace[t]] if t in replace else parts[int(idx)]
            dbm, rssi, packet = channel(item, initial+pose[t,2], WAVELENGTH)
            if dbm is not None:
                raw[t] = dbm
            if packet is not None:
                signal[t], csi[t] = rssi,packet
    received = np.isfinite(signal)
    check(np.array_equal(raw>=-84, received), "Packet gate")
    power = 15+10*np.log10(np.mean(abs(csi[received].astype(complex))**2,axis=(1,2)))
    check(np.allclose(power,signal[received],atol=1.e-4,rtol=0), "Power mismatch")
    with TemporaryDirectory(dir=out) as staging:
        dest = Path(staging)/name
        dest.mkdir()
        for file in ("navigation.json","robot.eval.json","robot.maps.gz"):
            shutil.copyfile(source/file,dest/file)
        np.savez_compressed(dest/"history.npz",pose=pose,actions=actions,received=received,rssi=signal,csi=csi)
        changes, unique = correct_labels(source,dest,targets,direct)
        # All privileged fields stay outside the observation reader.
        save(dest/"radio.eval.json", dict(clean=[float(v) if np.isfinite(v) else None for v in raw],
             flags=flags, target_changes=changes, exact_receivers=sorted(replace), solve_batches=history,
             control_max_db=max(fixed_errors,default=0.), unique=unique, cells=len(visited)))
        save(dest/"done.json",dict(index=i,task=spec,manifest=digest(out/"manifest.json"),
             sha={p.name:digest(p) for p in dest.iterdir()}))
        dest.rename(out/"tasks"/name)
    return i,len(visited),int(received.sum()),len(changes),len(replace)


def main(src, audit, out, workers):
    from wifinav_v2_rebuild import isolate_receivers
    report = load(audit)
    meta = load(src/"manifest.json")
    sha = digest(src/"manifest.json")
    check(meta["map_source"] == MAP_SOURCE and report["manifest"] == sha and meta["index"]==INDEX, "Wrong inputs")
    check(ROOT/"runtime/diagnostics" in out.resolve().parents and not out.exists(), "Use a fresh runtime directory")
    idx = load(verified(PACKAGE/"index.json",INDEX))
    scenes = {v["scene"]:v for v in load(verified(BASE/"audit03/manifest.json",idx["manifest"]))["scenes"]}
    count = len(report["rows"])
    check(0 < count <= len(meta["tasks"]), "Missing audit")
    jobs = []
    for i,row in enumerate(report["rows"]):
        spec = meta["tasks"][i]
        scene, floor = spec["scene"],spec["floor"]
        folder = src/"tasks"/f"{i:05d}"
        rec = load(folder/"done.json")
        check(row["scene"] == scene and rec["task"] == spec and rec["manifest"]==sha, "Mismatched task")
        for file,pin in rec["sha"].items():
            verified(folder/file,pin)
        geometry_sha = scenes[scene]["files"][f"radio02/{scene}.geometry.json"]
        jobs.append((src,out,i,spec,idx["masks"][scene+"/"+floor],geometry_sha,row["flagged"]))
    (out/"tasks").mkdir(parents=True)
    save(out/"manifest.json",dict(source_sha=sha,source=str(src.relative_to(ROOT)),commit=commit(),
         profile=meta["profile"],model=meta["model"],tasks=meta["tasks"][:count],warmup=meta["warmup"],
         map_source=MAP_SOURCE,radio=VERSION,audit_sha=digest(audit),depth=6,rays=50000,gate_dbm=-84,
         label="fixed_orientation_clean",weight="inverse_count_per_episode_nearest_20cm"))
    with ProcessPoolExecutor(workers, initializer=isolate_receivers,
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        for r in pool.map(replay,jobs):
            print(r,flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("audit",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--workers",type=int,default=6)
    args = parser.parse_args()
    main(args.source.resolve(),args.audit,args.output.resolve(),args.workers)
