"""Recertify completed AP blocks and retry only absent blocks after worker rejection.

The original writer opens the NPZ after all capacity splits, primary controls
and finite checks. A failed future can stop parent-side metadata writes while
other workers finish their NPZ files. Never treat missing counters as zero.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import numpy as np
from wifinav_ap160 import (ROOT, WIRE, RULES, CAP, BLOCK, BATCH, chunks, chunkname, plan,
                            source, checked, load, digest, save, commit, isolate_receivers, transmitted)

SOLVER="79c254abab16d7390af8ff0022c9fec204ec8c8bae41e66dd3fd9bb6a175dad7"
SCHEDULE="857d641e056fa534e7eb1632c5a4ddc8b2d6397a36e1359bf40c5ec987399777"
RETRY=[500000,250000,1000000,225000,375000]
PART=128


def validate(z,original,baseline):
    db,m=z["clean"],z["method"]
    assert db.shape==m.shape==original.shape and np.isfinite(db).all()
    assert np.isin(m,[1,2,3,4]).all()
    if baseline:
        assert np.array_equal(np.isfinite(original),m==1)
        assert np.allclose(db[m==1],original[m==1],rtol=0,atol=.01)
    return np.bincount(m,minlength=5).tolist()


def retry(job):
    from audit_objectnav_ap_receiver import WAVELENGTH,make_scene,simulate
    from sionna.rt import PathSolver
    out,f,j,i,begin=job
    fid=f["fid"]
    g=load(source(f["rec"],WIRE+"/"+f["scene"]+".geometry.json"))
    g["floors"][fid]["candidates"]=[f["anchors"][j]]
    with np.load(source(f["rec"],WIRE+"/"+f["stem"]+".npz")) as z:
        xyz=z["xyz"][begin:begin+PART]
    power=np.full(len(xyz),np.nan)
    method=np.zeros(len(xyz),np.uint8)
    sides=np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    counts=[]
    attempts=[]
    def trace(ids,phase,depth,samples):
        solver=PathSolver(deterministic=True)
        if phase==3:
            solver._candidate_generator=transmitted
        cap=1200000 if phase==4 else CAP
        tally=[]
        _,_,obs=simulate(world,structure,g,dict(floor=fid,case="offline-power-only"),
            xyz[ids],np.broadcast_to(sides,(len(ids),4,2)),max_interactions=depth,
            deterministic=True,consolidate_rays=True,ray_samples=samples or 50000,
            path_limit=cap,candidate_counts=tally,solver=solver)
        amount,=tally
        counts.append((phase,len(ids),amount))
        if amount>=cap:
            if len(ids)==1:
                raise ValueError("Saturated singleton")
            for part in np.array_split(ids,2):
                trace(part,phase,depth,samples)
            return
        assert len(obs)==len(ids)
        for k,r in zip(ids,obs):
            if phase==4:
                attempts.append([int(begin+k),samples,r["paths"],r["clean_dbm"]])
            if r["clean_dbm"] is not None and np.isfinite(r["clean_dbm"]):
                power[k]=r["clean_dbm"]
                method[k]=phase
    with TemporaryDirectory(dir=out) as tmp:
        world,structure=make_scene(g,Path(tmp))
        for phase,(depth,samples) in enumerate(RULES["passes"],1):
            targets=np.flatnonzero(method==0)
            for a in range(0,len(targets),BATCH):
                trace(targets[a:a+BATCH],phase,depth,samples)
        for k in np.flatnonzero(method==0):
            for samples in RETRY:
                trace(np.array([k]),4,12,samples)
                if method[k]:
                    break
    return chunkname(f,j,i),begin,power,method,counts,attempts


def run(root,out,workers):
    assert __debug__ and ROOT/"runtime/diagnostics" in out.parents
    checked(Path(__file__).with_name("wifinav_ap160.py"),SOLVER)
    checked(root/"schedule.json",SCHEDULE)
    plan_data=plan(root)
    assert plan_data["commit"].startswith("3b307bf")
    out.mkdir()
    (out/"blocks").mkdir()
    shutil.copyfile(root/"schedule.json",out/"schedule.json")
    jobs=list(chunks(plan_data["floors"]))
    todo=[]
    archive={}
    for f,j,i in jobs:
        name=chunkname(f,j,i)
        path=root/"blocks"/(name+".npz")
        log=path.with_suffix(".json")
        if not path.exists():
            assert not log.exists()
            todo.extend((out,f,j,i,k) for k in range(i,min(i+BLOCK,f["sites"]),PART))
            continue
        code=digest(path)
        if log.exists():
            assert load(log)["sha"]==code
        archive[name]=code
    assert len(jobs)==960
    save(out/"recovery.json",dict(commit=commit(),origin=str(root.relative_to(ROOT)),
         stored=archive,solver=SOLVER,schedule=SCHEDULE,retry=RETRY,parts=len(todo),
         missing=sorted({chunkname(f,j,i) for _,f,j,i,k in todo})))
    print("stored",len(archive),"retry jobs",len(todo),flush=True)
    new={}
    with ProcessPoolExecutor(workers,initializer=isolate_receivers,
            mp_context=multiprocessing.get_context("spawn")) as pool:
        for result in as_completed([pool.submit(retry,job) for job in todo]):
            name,begin,power,method,counts,attempts=result.result()
            new.setdefault(name,{})[begin]=(power,method,counts,attempts)
            print(name,begin,attempts,flush=True)
    index={}
    provenance={}
    modes=np.zeros(5,int)
    for f,j,i in jobs:
        name=chunkname(f,j,i)
        with np.load(source(f["rec"],WIRE+"/"+f["stem"]+".npz")) as z:
            old=z["clean"][i:i+BLOCK]
        target=out/"blocks"/(name+".npz")
        if name in archive:
            src=root/"blocks"/target.name
            record=src.with_suffix(".json")
            shutil.copyfile(checked(src,archive[name]),target)
            checked(target,archive[name])
            data=load(record) if record.exists() else {}
            origin="original" if data else "recertified"
            counts=data.get("counts")
            attempts=[]
        else:
            pieces=new[name]
            assert sorted(pieces)==list(range(i,i+len(old),PART))
            ordered=[pieces[k] for k in sorted(pieces)]
            with target.open("xb") as file:
                np.savez_compressed(file,clean=np.concatenate([part[0] for part in ordered]),
                                    method=np.concatenate([part[1] for part in ordered]))
            counts=[c for part in ordered for c in part[2]]
            attempts=[a for part in ordered for a in part[3]]
            origin="rerun"
        with np.load(target) as z:
            tally=validate(z,old,j==0)
        if counts is not None:
            assert all(c<(1200000 if phase==4 else CAP) or size>1 for phase,size,c in counts)
        modes+=tally
        provenance[origin]=provenance.get(origin,0)+1
        meta=target.with_suffix(".json")
        save(meta,dict(sha=digest(target),source=tally,n=len(old),counts=counts,origin=origin,attempts=attempts))
        index[name]=digest(meta)
    save(out/"radio.json",dict(schedule=SCHEDULE,blocks=index,provenance=provenance,
         recovery=digest(out/"recovery.json"),modes=modes.tolist()))
    print("Verified",len(index),provenance,modes,digest(out/"radio.json"),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("--workers",type=int,default=28)
    args=p.parse_args()
    run(args.root.resolve(),args.dest.resolve(),args.workers)
