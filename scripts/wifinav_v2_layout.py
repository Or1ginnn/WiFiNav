"""Stratified Train 500 AP relocation. Freeze all anchors before running the radio solver."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from pathlib import Path
import random
import shutil

import numpy as np

from wifinav_v2_train import ROOT, digest, load, save, commit

SEED = "wifinav-v2-train500-layout-01"
OLD = "b8daf1a6e6cb25a567ccc1b7c013edad1b360a61c88988a7cd0d02931bd2043c"
BANDS = ("center","middle","edge")
CHUNK = 128*24


def assign(counts):
    keys = sorted(counts)
    quotas = dict(zip(BANDS,(150,200,150)))
    labels = ["center"]*14+["middle"]*18+["edge"]*14
    if len(keys)!=len(labels) or sum(counts.values())!=500:
        raise ValueError("Expected the original 46 floors and 500 tasks")
    rng = random.Random(SEED)
    for _ in range(100000):
        rng.shuffle(labels)
        totals = Counter()
        for key,label in zip(keys,labels):
            totals[label] += counts[key]
        if totals == quotas:
            return dict(zip(keys,labels))
    raise ValueError("No exact balanced allocation")


def pick(key,band,legal):
    # Candidate order in the original frozen pool is increasing center distance.
    idx = BANDS.index(band)
    group = [int(i) for i in np.array_split(legal,3)[idx] if i!=legal[0]]
    if not group:
        raise ValueError(f"Not enough legal anchors in {key}/{band}")
    return random.Random(SEED+"/"+key).choice(group)


def prepare(args):
    import drjit as dr
    from run_objectnav_ap_radio import physical_mesh, floor_matches, FLOOR_ALIGNMENT_TOLERANCE_M
    dr.set_thread_count(2)
    base, out, rec, allocation = args
    scene = rec["scene"]
    g = load(base/f"{scene}.pool.json")
    prev = load(base/"radio01"/f"{scene}.geometry.json")
    surface = physical_mesh(ROOT/"data/scene_datasets"/g["source_ref"])[0]
    checks = {}
    for fid,f in g["floors"].items():
        key = scene+"/"+fid
        candidates = f["candidates"]
        legal = np.flatnonzero(floor_matches(surface,[a["xyz"] for a in candidates],FLOOR_ALIGNMENT_TOLERANCE_M))
        old = prev["floors"][fid]["candidates"][0]["xyz"]
        assert candidates[legal[0]]["xyz"] == old
        band = allocation[key]
        i = pick(key,band,legal)
        assert candidates[i]["xyz"] != old
        checks[fid] = dict(candidate_count=len(candidates),matched=len(legal),chosen_rank=i+1,
                           legal_rank=legal.tolist().index(i)+1,band=band,previous_xyz=old,seed=SEED)
        f["candidates"] = [dict(candidates[i],id="AP-01")]
        name = f"{scene}.{fid}.texture.json"
        assert digest(base/"radio01"/name)==rec["files"]["radio01/"+name]
        shutil.copyfile(base/"radio01"/name,out/name)
    g["ap_floor_validation"]=checks
    save(out/f"{scene}.geometry.json",g)
    return scene,checks


def simulate_chunk(args):
    import drjit as dr
    from run_objectnav_ap_radio import floor_grid
    from wifinav_v2_radio import make_scene, simulate_floor
    dr.set_thread_count(2)
    out, scene, fid, start = args
    g = load(out/f"{scene}.geometry.json")
    folder = out/"chunks"/f"{scene}.{fid}.{start}"
    folder.mkdir()
    xyz = floor_grid(g["floors"][fid],.1)[2][start:start+CHUNK]
    world,structure = make_scene(g,folder)
    stats = simulate_floor(world,structure,g,fid,xyz,folder/"block.npz",offset=start)
    return scene,fid,start,stats


def assemble(base,out,scene,rev,parts):
    from run_objectnav_ap_radio import floor_grid
    from wifinav_v2_radio import CAPTURE_DBM, MAX_INTERACTIONS, TX_DBM
    g = load(out/f"{scene}.geometry.json")
    wire = dict(commit=rev, pool_sha=digest(base/f"{scene}.pool.json"), frequency_hz=5540000000,
                interaction_limit=MAX_INTERACTIONS, tx_dbm=TX_DBM, gate=CAPTURE_DBM, floors={},
                geometry_sha=digest(out/f"{scene}.geometry.json"), layout_sha=digest(out/"layout.json"))
    for fid,f in g["floors"].items():
        mask,step,xyz = floor_grid(f,.1)
        blocks = []
        for i in range(0,len(xyz),CHUNK):
            p=out/"chunks"/f"{scene}.{fid}.{i}"/"block.npz"
            assert digest(p)==parts[scene,fid,i]["sha256"]
            with np.load(p) as arr:
                blocks.append(dict(arr))
        data={k:np.concatenate([b[k] for b in blocks]) for k in blocks[0]}
        assert np.array_equal(data["xyz"],xyz)
        path=out/f"{scene}.{fid}.npz"
        with path.open("xb") as file:
            np.savez_compressed(file,**data)
        wire["floors"][fid]=dict(step=step,shape=mask.shape,sha256=digest(path),cells=len(xyz),
            mask=base64.b64encode(np.packbits(mask).tobytes()).decode(),received=int(data["receipt"].sum()),
            below=int((data["clean"]<CAPTURE_DBM).sum()),no_path=int(np.isnan(data["clean"]).sum()))
    save(out/f"{scene}.radio.json",wire)


def run(base,out,workers):
    from run_objectnav_ap_radio import floor_grid
    from concurrent.futures import as_completed
    import drjit as dr
    dr.set_thread_count(2)
    rev=commit()
    assert digest(base/"audit01/manifest.json")==OLD
    manifest=load(base/"audit01/manifest.json")
    counts=Counter()
    jobs=[]
    for rec in manifest["scenes"]:
        s=rec["scene"]
        for name in (f"{s}.pool.json",f"radio01/{s}.geometry.json"):
            assert digest(base/name)==rec["files"][name]
        g=load(base/f"{s}.pool.json")
        counts.update(s+"/"+t["floor"] for t in g["tasks"])
        for fid,f in g["floors"].items():
            jobs.extend((out,s,fid,i) for i in range(0,len(floor_grid(f,.1)[2]),CHUNK))
    allocation=assign(counts)
    out.mkdir()
    (out/"chunks").mkdir()
    with ProcessPoolExecutor(workers,mp_context=multiprocessing.get_context("spawn")) as pool:
        checks=dict(pool.map(prepare,[(base,out,r,allocation) for r in manifest["scenes"]]))
        save(out/"layout.json",dict(seed=SEED,commit=rev,original=OLD,counts=counts,allocation=allocation,checks=checks))
        print("Frozen",len(counts),"floors",len(jobs),"blocks",flush=True)
        # Larger floors first. Every block starts at the same original 128-cell seed boundary.
        per_scene=Counter(job[1] for job in jobs)
        results=[pool.submit(simulate_chunk,job) for job in sorted(jobs,key=lambda a:-per_scene[a[1]])]
        parts={}
        for future in as_completed(results):
            s,fid,start,stats=future.result()
            parts[s,fid,start]=stats
            per_scene[s]-=1
            print(len(parts),s,fid,start,stats["cells"],flush=True)
            if per_scene[s]==0:
                assemble(base,out,s,rev,parts)
    assert commit()==rev


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("out")
    p.add_argument("--workers",type=int,default=20)
    a=p.parse_args()
    run(a.base,a.base/a.out,a.workers)
