"""Last independent 500k-ray pass on every through-only site, irrespective of tasks."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing
from tempfile import TemporaryDirectory
from pathlib import Path

import numpy as np

from wifinav_val_complete import (ROOT, OLD, CHUNK, SETTINGS, batches, digest, checked,
                                   commit, inventory, isolate_receivers, load, save)

REFINE = dict(samples=500000, cap=800000, depth=12, seed=86, scope="all_through_only")


def simulate_floor(job, config=REFINE):
    from audit_objectnav_ap_receiver import make_scene, simulate, WAVELENGTH
    scene, floor, ids, dest = job
    from sionna.rt import PathSolver
    g = load(OLD/(scene+".geometry.json"))
    with np.load(OLD/f"{scene}.{floor}.npz") as z:
        xyz = z["xyz"]
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    counts = []
    def search(group):
        if len(group)>config.get("batch",16):
            a,b=np.array_split(group,2)
            return search(a)+search(b)
        off=int(group[0])//128*128
        row=dict(case=f"train-v2/{g['source_ref']}/{floor}/{off}",floor=floor)
        log=[]
        _, packets, obs=simulate(world,structure,g,row,xyz[group],
            np.broadcast_to(sides,(len(group),4,2)),max_interactions=config["depth"],
            deterministic=True,consolidate_rays=True,ray_samples=config["samples"],
            path_limit=config["cap"],candidate_counts=log,solver=PathSolver(deterministic=True),
            receiver_offsets=(group-off).tolist())
        count,=log
        counts.append([int(group[0]),len(group),count])
        if count>=config["cap"]:
            if len(group)==1:
                raise ValueError("Saturated singleton")
            a,b=np.array_split(group,2)
            return search(a)+search(b)
        assert len(group)==len(obs)==len(packets)
        return [(int(i),r["clean_dbm"] if r["clean_dbm"] is not None else np.nan,
                 *(packet if packet is not None else (np.nan,np.zeros((4,64),complex))))
                for i,r,packet in zip(group,obs,packets)]
    with TemporaryDirectory(dir=dest) as scratch:
        world,structure=make_scene(g,Path(scratch))
        result=[r for group in batches(ids) for r in search(group)]
    name=f"{scene}.{floor}.{ids[0]}.npz"
    with (dest/name).open("xb") as stream:
        np.savez_compressed(stream,**dict(zip(("index","clean","measured","csi"),zip(*result))))
    return name, dict(sha=digest(dest/name),counts=counts)


def apply_refinement(dest,stem,manifest,data):
    mask=data["method"]==5
    ids=np.flatnonzero(mask)
    data["final_search"]=np.full(data["clean"].shape,np.nan)
    data["method"][ids]=6
    for start in range(0,len(ids),128):
        idx=ids[start:start+128]
        name=f"{stem}.{idx[0]}.npz"
        meta=manifest["files"][name]
        assert all(n<REFINE["cap"] or size>1 for pos,size,n in meta["counts"])
        with np.load(checked(dest/name,meta["sha"])) as z:
            assert np.array_equal(z["index"],idx)
            a=z["clean"]
            assert not np.isinf(a).any()
            use=np.isfinite(a)
            assert np.array_equal(np.isfinite(z["measured"]),a>=-84)
            assert not z["csi"][~(a>=-84)].any()
            data["final_search"][idx]=a
            data["method"][idx[use]]=5
            data["receipt"][idx[use]]=a[use]>=-84
            for k in ("clean","measured","csi"):
                data[k][idx[use]]=z[k][use]
    assert np.array_equal(mask,data["method"]>=5)


def main(root,dest,workers):
    assert __debug__ and ROOT/"runtime/diagnostics" in dest.parents
    cfg=load(root/"settings.json")
    assert cfg["config"]==SETTINGS and not cfg["pilot"]
    assert cfg["script"]==digest(Path(__file__).with_name("wifinav_val_complete.py"))
    _,floors=inventory()
    jobs=[]
    inputs={}
    for stem,ids in floors.items():
        remaining=[]
        for start in range(0,len(ids),CHUNK):
            p=root/"blocks"/f"{stem}.{start}.json"
            inputs[p.name]=digest(p)
            with np.load(checked(p.with_suffix(".npz"),load(p)["sha"])) as a:
                assert np.array_equal(a["index"],ids[start:start+CHUNK])
                remaining.extend(a["index"][a["method"]==5])
        for i in range(0,len(remaining),128):
            jobs.append((*stem.split("."),np.array(remaining[i:i+128]),dest))
    dest.mkdir()
    protocol=dict(config=REFINE,commit=commit(),input_sha=digest(root/"settings.json"),blocks=inputs)
    save(dest/"protocol.json",protocol)
    print("jobs",len(jobs),"sites",sum(len(j[2]) for j in jobs),flush=True)
    files={}
    with ProcessPoolExecutor(workers,initializer=isolate_receivers,
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        for f in as_completed([pool.submit(simulate_floor,j) for j in sorted(jobs,key=lambda j:-len(j[2]))]):
            name,meta=f.result()
            files[name]=meta
            print(name,flush=True)
    assert len(files)==len(jobs)
    save(dest/"manifest.json",dict(protocol=digest(dest/"protocol.json"),files=files))
    print("Complete",len(files),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("--workers",type=int,default=24)
    args=p.parse_args()
    main(args.root.resolve(),args.dest.resolve(),args.workers)
