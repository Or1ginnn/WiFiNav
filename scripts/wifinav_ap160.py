"""Train-only AP placement experiment, with a frozen primary and per-cell provenance."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import multiprocessing
import numpy as np

from wifinav_v2_train import ROOT, commit, digest, load, save
from wifinav_v2_rebuild import isolate_receivers, CAP, BATCH
from wifinav_val_complete import checked, transmitted

BASE=ROOT/"runtime/diagnostics/wifinav_v2_train500_20261212"
PIN="c76b2abf7ec9005221ab286164fce1ddcf53b315cce7f4acfe3a5f688f1933bf"
WIRE="radio_fix6_04"
ROUTES="routes_fix6_04"
BLOCK=1024
RULES=dict(tasks=184,floors=10,anchors=16,grid=.05,radio=.1,gate=-84,severe=-75,weak=-67,
           limit=2,seed=86,passes=[[6,50000],[12,200000],[32,0]],cap=CAP,batch=BATCH,
           rank="robust_rescues_then_fewer_both_fail_then_shorter_then_id",
           both_fail_limit="max(20%,original)",selection="10_area_midpoints",block=BLOCK)


def sample(entries):
    ordered=sorted(entries)
    if len(ordered)<10:
        raise ValueError("Not enough distinct floors")
    return [ordered[(2*i+1)*len(ordered)//20] for i in range(10)]


def choose(xz,start,n=16):
    selected=[start]
    d=np.full(len(xz),np.inf)
    while len(selected)<n:
        d=np.minimum(d,np.linalg.norm(xz-xz[selected[-1]],axis=1))
        if d.max()<=0:
            raise ValueError("Insufficient distinct AP anchors")
        selected.append(int(d.argmax()))
    return selected


def source(rec,name):
    return checked(BASE/name,rec["files"][name])


def freeze(out):
    import drjit as dr
    from run_objectnav_ap_radio import physical_mesh,floor_matches,FLOOR_ALIGNMENT_TOLERANCE_M
    dr.set_thread_count(2)
    manifest=load(checked(BASE/"audit_fix6_04/manifest.json",PIN))
    assert manifest["split"]=="train" and manifest["radio_dir"]==WIRE and manifest["routes_dir"]==ROUTES
    scenes={rec["scene"]:rec for rec in manifest["scenes"]}
    eligible=[]
    for s,rec in scenes.items():
        g=load(source(rec,f"{WIRE}/{s}.geometry.json"))
        counts=Counter(t["floor"] for t in g["tasks"])
        fid=max(sorted(counts),key=counts.get)
        if counts[fid]>=10:
            wire=load(source(rec,f"{WIRE}/{s}.radio.json"))
            eligible.append((wire["floors"][fid]["cells"],s,fid,counts[fid]))
    floors=[]
    for count,s,fid,n in sample(eligible):
        rec=scenes[s]
        pool=load(source(rec,s+".pool.json"))
        g=load(source(rec,f"{WIRE}/{s}.geometry.json"))
        stem=s+"."+fid
        for name in [f"{WIRE}/{stem}.npz",f"{WIRE}/{stem}.texture.json",f"{ROUTES}/{s}.routes.json"]:
            source(rec,name)
        cs=pool["floors"][fid]["candidates"]
        old,=g["floors"][fid]["candidates"]
        surface=physical_mesh(ROOT/"data/scene_datasets"/g["source_ref"])[0]
        ok=np.flatnonzero(floor_matches(surface,[c["xyz"] for c in cs],FLOOR_ALIGNMENT_TOLERANCE_M))
        valid=[cs[i] for i in ok]
        start=next(i for i,c in enumerate(valid) if c["xyz"]==old["xyz"])
        xz=np.array([c["xyz"] for c in valid])[:,[0,2]]
        ids=choose(xz,start)
        picks=[dict(valid[i],id=f"AP-{j+1:02d}",pool_rank=int(ok[i])+1) for j,i in enumerate(ids)]
        rows=[t["source_row"] for t in g["tasks"] if t["floor"]==fid]
        assert len(set(rows))==n
        floors.append(dict(stem=stem,scene=s,fid=fid,rec=rec,sites=count,rows=rows,
                           anchors=picks,legal=len(ok),band=g["ap_floor_validation"][fid]["band"]))
        print(stem,n,len(ok),flush=True)
    assert sum(len(f["rows"]) for f in floors)==RULES["tasks"]
    save(out/"schedule.json",dict(commit=commit(),source=PIN,script=digest(Path(__file__)),
                                  config=RULES,floors=floors,eligible=eligible))


def plan(out):
    p=load(out/"schedule.json")
    assert p["config"]==RULES and p["source"]==PIN and p["script"]==digest(Path(__file__))
    return p


def chunks(floors):
    for f in floors:
        for j in range(16):
            for i in range(0,f["sites"],BLOCK):
                yield f,j,i


def chunkname(f,j,i):
    return f'{f["stem"]}.{j+1:02d}.{i}'


def solve(job):
    from audit_objectnav_ap_receiver import WAVELENGTH,make_scene,simulate
    from sionna.rt import PathSolver
    out,f,j,start=job
    key=chunkname(f,j,start)
    path=out/"blocks"/(key+".npz")
    s,fid,stem=f["scene"],f["fid"],f["stem"]
    g=load(BASE/WIRE/(s+".geometry.json"))
    g["floors"][fid]["candidates"]=[f["anchors"][j]]
    with np.load(BASE/WIRE/(stem+".npz")) as z:
        xyz=z["xyz"][start:start+BLOCK]
        original=z["clean"][start:start+BLOCK]
    assert len(xyz)==min(f["sites"]-start,BLOCK)
    sides=np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    clean=np.full(len(xyz),np.nan)
    method=np.zeros(len(xyz),dtype=np.uint8)
    counts=[]
    def group(ids,phase):
        depth,samples=RULES["passes"][phase-1]
        solver=PathSolver(deterministic=True)
        if phase==3:
            solver._candidate_generator=transmitted
        tally=[]
        _,_,obs=simulate(world,structure,g,dict(floor=fid,case="offline-power-only"),
            xyz[ids],np.broadcast_to(sides,(len(ids),4,2)),max_interactions=depth,
            deterministic=True,consolidate_rays=True,ray_samples=samples or 50000,
            path_limit=CAP,candidate_counts=tally,solver=solver)
        amount,=tally
        counts.append((phase,len(ids),amount))
        if amount>=CAP:
            if len(ids)==1:
                raise ValueError("Saturated singleton")
            for subset in np.array_split(ids,2):
                group(subset,phase)
            return
        assert len(ids)==len(obs)
        for i,o in zip(ids,obs):
            assert not method[i]
            if o["clean_dbm"] is not None:
                clean[i]=o["clean_dbm"]
                method[i]=phase
    with TemporaryDirectory(dir=out) as tmp:
        world,structure=make_scene(g,Path(tmp))
        for phase in (1,2,3):
            ids=np.flatnonzero(method==0)
            for offset in range(0,len(ids),BATCH):
                group(ids[offset:offset+BATCH],phase)
            if phase==1 and j==0:
                assert np.allclose(clean,original,equal_nan=True,rtol=0,atol=.01),key
    assert np.isfinite(clean).all() and method.min()>0
    with path.open("xb") as stream:
        np.savez_compressed(stream,clean=clean,method=method)
    return key,dict(sha=digest(path),counts=counts,n=len(clean),source=np.bincount(method,minlength=4).tolist())


def run(out,workers):
    p=plan(out)
    assert p["commit"]==commit()
    blocks=out/"blocks"
    blocks.mkdir(exist_ok=True)
    jobs=[]
    for f,j,i in chunks(p["floors"]):
        key=chunkname(f,j,i)
        file=blocks/(key+".json")
        if file.exists():
            checked(blocks/(key+".npz"),load(file)["sha"])
        else:
            jobs.append((out,f,j,i))
    print("jobs",len(jobs),flush=True)
    with ProcessPoolExecutor(workers,initializer=isolate_receivers,
            mp_context=multiprocessing.get_context("spawn")) as pool:
        futures=[pool.submit(solve,v) for v in sorted(jobs,key=lambda a:(a[2]!=0,-a[1]["sites"],a[2]))]
        for future in as_completed(futures):
            key,info=future.result()
            save(blocks/(key+".json"),info)
            print(key,info["source"],flush=True)
    hashes={k:digest(blocks/(k+".json")) for k in (chunkname(*job) for job in chunks(p["floors"]))}
    save(out/"radio.json",dict(schedule=digest(out/"schedule.json"),blocks=hashes))
    print("Complete",len(hashes),flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("freeze","run"))
    cli.add_argument("dest",type=Path)
    cli.add_argument("--workers",type=int,default=40)
    a=cli.parse_args()
    dest=a.dest.resolve()
    assert __debug__ and ROOT/"runtime/diagnostics" in dest.parents
    if a.action=="freeze":
        dest.mkdir()
        freeze(dest)
    else:
        run(dest,a.workers)
