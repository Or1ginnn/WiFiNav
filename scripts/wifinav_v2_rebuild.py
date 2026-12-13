"""Rebuild the two propagation limits on the exact mixed-layout Train pilot."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing
from pathlib import Path
import shutil

import numpy as np

from wifinav_v2_train import commit, load, save, digest
from probe_wifinav_v2_missing import NEW, block_start

CAP, BATCH, CHUNK = 400000, 16, 512
DEPTHS = (3, 6)


SLOTS = 1000000
SOLVER_SHA = "d53fa5f02667e2aa647b5de2650c4d63f7d077f5a380723a62decbaede7a7ed9"


def isolate_receivers():
    """Scope Sionna's two duplicate filters to a single receiver in each spawned process.

    Hash a path just like target zero in a standalone call, then offset both
    counters into that receiver's private slice. No dependency files change.
    """
    import drjit as dr
    dr.set_thread_count(1)
    from sionna.rt.path_solvers import sb_deterministic as sb
    if digest(Path(sb.__file__)) != SOLVER_SHA:
        raise RuntimeError("Unverified Sionna deterministic path generator")
    original = sb.hash_for_target
    def by_receiver(t_idx, running_path_hash, counter_size, source_indices):
        assert counter_size == SLOTS * BATCH
        local = original(t_idx * 0, running_path_hash, SLOTS, source_indices * 0)
        return local + t_idx * SLOTS + source_indices * counter_size
    sb.SBCandidateGenerator.MIN_SPEC_COUNT_SIZE = SLOTS * BATCH
    sb.hash_for_target = by_receiver


def solve(world, structure, g, fid, xyz, start, depth, history, cap=CAP, *, components=None):
    from audit_objectnav_ap_receiver import simulate, WAVELENGTH
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]]) * WAVELENGTH/4
    skip = start % 128
    assert 0 < len(xyz) <= BATCH and skip + len(xyz) <= 128
    row = dict(case=f"train-v2/{g['source_ref']}/{fid}/{start-skip}", floor=fid)
    counts = []
    local = [] if components is not None else None
    _, packets, records = simulate(world, structure, g, row, xyz,
        np.broadcast_to(sides, (len(xyz),4,2)), max_interactions=depth, deterministic=True,
        consolidate_rays=True, ray_samples=50000, path_limit=cap, candidate_counts=counts, skip_receivers=skip,
        components=local)
    count, = counts
    history.append([start,len(xyz),count])
    if count >= cap:
        if len(xyz) == 1:
            raise RuntimeError("Candidate buffer full on singleton")
        half = len(xyz)//2
        return (solve(world,structure,g,fid,xyz[:half],start,depth,history,cap,components=components) +
                solve(world,structure,g,fid,xyz[half:],start+half,depth,history,cap,components=components))
    if components is not None:
        assert len(local) == len(xyz)
        components.extend(local)  # Never publish the truncated parent batch.
    assert len(packets) == len(records) == len(xyz)
    return [(r["clean_dbm"], *p) if p is not None else (r["clean_dbm"],None,None)
            for r,p in zip(records,packets)]


def run_block(job):
    import drjit as dr
    dr.set_thread_count(1)
    from audit_objectnav_ap_receiver import make_scene
    base, work, scene, fid, start, probe, *options = job
    old, depths = options or (base/"radio_mix01",DEPTHS)
    g = load(old/f"{scene}.geometry.json")
    folder = work/f"{scene}.{fid}.{start}"
    folder.mkdir()
    world, structure = make_scene(g, folder)
    with np.load(old/f"{scene}.{fid}.npz") as f:
        xyz = f["xyz"][start:start+(16 if probe else CHUNK)]
    assert dr.thread_count()==1
    result = {}
    for depth in depths:
        history, rows = [], []
        def batch(i, rx, cap=CAP):
            return solve(world,structure,g,fid,rx,start+i,depth,history,cap)
        for i in range(0,len(xyz),BATCH):
            rows.extend(batch(i,xyz[i:i+BATCH]))
        clean = np.array([r[0] for r in rows], dtype=float)
        if probe:
            checks = {}
            for name, other in (("repeat",batch(0,xyz)),
                                ("reverse",batch(0,xyz[::-1])[::-1]),
                                ("eight",batch(0,xyz[:8])+batch(8,xyz[8:])),
                                ("double",batch(0,xyz,2*CAP))):
                v = np.array([r[0] for r in other],dtype=float)
                delta = np.abs(v-clean)
                checks[name] = dict(max_db=float(np.max(delta[np.isfinite(delta)], initial=0)),
                    changes=[int(np.sum((clean>=t)!=(v>=t))) for t in (-np.inf,-84,-75,-67)])
            result[depth] = dict(history=history,checks=checks)
            continue
        measured = np.array([r[1] for r in rows],dtype=float)
        csi = np.zeros((len(xyz),4,64),dtype=np.complex64)
        for i,(_,_,h) in enumerate(rows):
            if h is not None:
                csi[i] = h
        receipt = np.isfinite(measured)
        assert np.array_equal(receipt,clean>=-84)
        path = folder/f"{depth}.npz"
        with path.open("xb") as f:
            np.savez_compressed(f,xyz=xyz,clean=clean,measured=measured,receipt=receipt,csi=csi)
        result[depth] = dict(history=history,sha=digest(path))
    return scene,fid,start,result


def assemble(base,work,out,scene,rev,parts,depth,*,source=None,pin=NEW):
    old = source or base/"radio_mix01"
    wire = load(old/f"{scene}.radio.json")
    wire.update(commit=rev,interaction_limit=depth,layout_sha=digest(out/"layout.json"),repair=dict(source=pin,batch=BATCH,cap=CAP,
                rays=50000,threads=1,slots_per_receiver=SLOTS,solver=SOLVER_SHA,probe=digest(work/"probe.json")))
    for fid, meta in wire["floors"].items():
        blocks, history = [], []
        for i in range(0,meta["cells"],CHUNK):
            rec = parts[scene,fid,i][depth]
            p = work/f"{scene}.{fid}.{i}/{depth}.npz"
            assert digest(p)==rec["sha"]
            with np.load(p) as block:
                blocks.append(dict(block))
            history.extend(rec["history"])
        data = {k:np.concatenate([b[k] for b in blocks]) for k in blocks[0]}
        with np.load(old/f"{scene}.{fid}.npz") as f:
            assert np.array_equal(data["xyz"],f["xyz"])
        path = out/f"{scene}.{fid}.npz"
        with path.open("xb") as f:
            np.savez_compressed(f,**data)
        meta.update(sha256=digest(path),received=int(data["receipt"].sum()),history=history,
                    below=int((data["clean"]<-84).sum()),no_path=int(np.isnan(data["clean"]).sum()))
    tmp = out/f"{scene}.pending"
    save(tmp,wire)
    tmp.rename(out/f"{scene}.radio.json")


def run(base,tag,workers):
    if not __debug__:
        raise RuntimeError("Assertions required")
    rev = commit()
    manifest = base/"audit_mix01/manifest.json"
    assert digest(manifest)==NEW
    work = base/f"rebuild_{tag}"
    work.mkdir()
    (work/"probe").mkdir()
    outs = {d:base/f"radio_fix{d}_{tag}" for d in DEPTHS}
    old = base/"radio_mix01"
    jobs, probes = [], []
    for out in outs.values():
        out.mkdir()
        shutil.copyfile(old/"layout.json",out/"layout.json")
    for rec in load(manifest)["scenes"]:
        s = rec["scene"]
        for name,sha in rec["files"].items():
            if name.startswith("radio_mix01/") or name.endswith(".pool.json"):
                assert digest(base/name)==sha
                if name.endswith((".geometry.json",".texture.json")):
                    for out in outs.values():
                        shutil.copyfile(base/name,out/Path(name).name)
        wire = load(old/f"{s}.radio.json")
        assert wire["layout_sha"]==digest(old/"layout.json")
        for fid,f in wire["floors"].items():
            n = f["cells"]
            probes.append((base,work/"probe",s,fid,block_start(s,fid,n),True))
            jobs.extend((base,work,s,fid,i,False) for i in range(0,n,CHUNK))
    print("Probe",len(probes),"floors. Production",len(jobs),"blocks",rev,flush=True)
    with ProcessPoolExecutor(workers,initializer=isolate_receivers,mp_context=multiprocessing.get_context("spawn")) as pool:
        results = list(pool.map(run_block,probes))
        save(work/"probe.json",dict(commit=rev,source=NEW,results=results))
        checks = [c for *_,rs in results for r in rs.values() for c in r["checks"].values()]
        print("Probe",len(checks),max(c["max_db"] for c in checks),
              np.sum([c["changes"] for c in checks],axis=0),flush=True)
        assert len(results)==46
        for *_, pair in results:
            for row in pair.values():
                for name,c in row["checks"].items():
                    assert not any(c["changes"]) and c["max_db"] < .01, (name,c)
        remaining = Counter(j[2] for j in jobs)
        futures = [pool.submit(run_block,j) for j in sorted(jobs,key=lambda j:-remaining[j[2]])]
        parts = {}
        for fut in as_completed(futures):
            s,fid,i,rs = fut.result()
            parts[s,fid,i] = rs
            remaining[s] -= 1
            print(len(parts),s,fid,i,[max(h[2] for h in r["history"]) for r in rs.values()],flush=True)
            if not remaining[s]:
                for depth,out in outs.items():
                    assemble(base,work,out,s,rev,parts,depth)
    assert commit()==rev


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("tag")
    p.add_argument("--workers",type=int,default=64)
    a = p.parse_args()
    run(a.base,a.tag,a.workers)
