"""Append-only Val radio completion. Preserve the primary mask and every solved cell."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np

from wifinav_v2_train import ROOT, commit, load, save, digest
from wifinav_v2_rebuild import BATCH, CAP, isolate_receivers
from wifinav_v2_route5 import PINS

BASE = ROOT/'runtime/diagnostics/wifinav_v2_val1000_20261212'
OLD = BASE/'radio01'
REF = ROOT/'runtime/diagnostics/wifinav_v2_route5_20261212/val01'
REF_SHA = "d4e1d42d8ef57fe8f9888fc7a48fa9ccf7b61a729e37d89cd57203ecb59d3635"
SETTINGS = dict(source=PINS["val"][1], routes=REF_SHA, seed=86, samples=[50000,200000,225000,250000],
                depth=12, direct_limit=32, cap=CAP, receivers=BATCH, gate=-84.,
                priority=["original","dense","deep","retry1","retry2","through"])
CHUNK = 256


def checked(path, sha):
    if digest(path) != sha:
        raise ValueError(f"Changed input {path}")
    return path


def inventory():
    m = load(checked(BASE/"audit01/manifest.json",SETTINGS["source"]))
    assert m["radio_dir"]==OLD.name and m["split"]=="val"
    floors = {}
    for rec in m["scenes"]:
        s = rec["scene"]
        g = load(checked(OLD/(s+".geometry.json"),rec["files"][f"radio01/{s}.geometry.json"]))
        for f in g["floors"]:
            k = s+"."+f
            path = checked(OLD/(k+".npz"),rec["files"]["radio01/"+k+".npz"])
            with np.load(path) as a:
                assert not np.isinf(a["clean"]).any()
                floors[k] = np.flatnonzero(np.isnan(a["clean"]))
    assert len(floors)==75 and sum(map(len,floors.values()))==28040
    return m, floors


def batches(indices):
    """Preserve the source simulator's timing and noise stream per 128 sites."""
    for block in np.unique(indices//128):
        group = indices[indices//128==block]
        for pos in range(0,len(group),BATCH):
            yield group[pos:pos+BATCH]


def control_block(pool):
    block = pool[len(pool)//2]//128
    return pool[pool//128==block][:BATCH]


def priority(dense, deep, retry1, retry2, through):
    if not np.isfinite(through):
        raise ValueError("Missing deterministic propagation, not a valid received power")
    for j,v in enumerate((dense,deep,retry1,retry2,through),1):
        if np.isfinite(v):
            return j


def transmitted(mi_scene, src_positions, tgt_positions, max_depth, **kwargs):
    """One through path, tracing surfaces backwards as in the image method."""
    import drjit as dr
    import mitsuba as mi
    from sionna.rt.constants import InteractionType
    from sionna.rt.path_solvers.paths_buffer import PathsBuffer

    n = dr.width(tgt_positions)
    assert dr.width(src_positions) == 1
    buf = PathsBuffer(n, max_depth, False)
    buf.advance_paths_counter(n)
    ix = dr.arange(mi.UInt, n)
    dr.scatter(buf.target_indices, ix, ix)
    active = dr.full(mi.Bool, True, n)
    d = dr.normalize(src_positions - tgt_positions)
    buf.set_k_tx(-d, active)
    buf.set_k_rx(d, active)
    origin = tgt_positions
    depth = dr.zeros(mi.UInt, n)
    hits = []
    for j in range(max_depth+1):
        ray = mi.Ray3f(origin, d)
        ray.maxt = dr.norm(src_positions-origin) - 1.e-5
        si = mi_scene.ray_intersect(ray, active=active)
        active = active & si.is_valid()
        if not dr.any(active):
            break
        if j == max_depth:
            raise ValueError("Direct segment not exhausted")
        hits.append((si.p, dr.reinterpret_array(mi.UInt, si.shape), si.prim_index, active))
        depth = dr.select(active, depth+1, depth)
        origin = dr.select(active, si.p + d*1.e-4, origin)
        dr.eval(origin, depth)
    for j,(p,shape,primitive,mask) in enumerate(hits):
        k = depth-j
        buf.set_vertex(k,p,mask)
        buf.set_shape(k,shape,mask)
        buf.set_primitive(k,primitive,mask)
        buf.set_interaction_type(k,mi.UInt(InteractionType.REFRACTION),mask)
        buf.set_prob(k,mi.Float(1.),mask)
    buf.valid = dr.full(mi.Bool, True, n)
    return buf


def run(job):
    from audit_objectnav_ap_receiver import make_scene, simulate, WAVELENGTH
    from sionna.rt import PathSolver
    from sionna.rt.path_solvers import paths_buffer, field_calculator, path_solver
    for module,sha in [(paths_buffer,"450ae7436205af1f519654d5723e16e4edc4303c3361e0921c9023c8bda0f892"),
                       (field_calculator,"8eb079049a4ecd76b76efb47378de69948c24eb4f6dea812cd29f06885c8ccf8"),
                       (path_solver,"421c3926a2d9c8dc77c7323752f04d4f9bfba79c5d8a3faa6494806d51a6d71b")]:
        checked(Path(module.__file__),sha)
    root,stem,start,ids = job
    scene,fid = stem.split(".")
    g = load(OLD/(scene+".geometry.json"))
    with np.load(OLD/(stem+".npz")) as z:
        xyz = z["xyz"]
        known = z["clean"]
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    evidence = []
    counts = []
    def solve(group, mode):
        direct = mode=="through"
        depth = {"control":6, "through":32}.get(mode,12)
        samples = {"dense":200000,"retry1":225000,"retry2":250000}.get(mode,50000)
        solver = PathSolver(deterministic=True)
        if direct:
            solver._candidate_generator = transmitted
        block = int(group[0])//128*128
        row = dict(case=f"train-v2/{g['source_ref']}/{fid}/{block}",floor=fid)
        tally = []
        _, packets, records = simulate(world,structure,g,row,xyz[group],
            np.broadcast_to(sides,(len(group),4,2)), max_interactions=depth,
            deterministic=True, consolidate_rays=True, diagnostic=True,
            ray_samples=samples, path_limit=CAP, candidate_counts=tally,
            solver=solver, receiver_offsets=(group-block).tolist(),specular=mode!="single")
        number, = tally
        counts.append([mode,int(group[0]),len(group),number])
        if number>=CAP:
            if len(group)==1:
                raise ValueError("Saturated singleton")
            a,b = np.array_split(group,2)
            return solve(a,mode)+solve(b,mode)
        assert len(group)==len(records)==len(packets)
        return [(r["clean_dbm"] if r["clean_dbm"] is not None else np.nan,
                 r["paths"],r["min_depth"],p) for r,p in zip(records,packets)]

    with TemporaryDirectory(dir=root) as scratch:
        world,structure = make_scene(g,Path(scratch))
        output = []
        runs = {}
        todo = ids
        for mode in SETTINGS["priority"][1:]:
            if mode.startswith("retry"):
                todo = np.array([i for i in todo if not any(np.isfinite(res[i][0])
                                 for res in runs.values())],dtype=int)
            else:
                todo = ids
            runs[mode] = {i:r for group in batches(todo) for i,r in zip(group,solve(group,mode))}
        for i in ids:
            choices = [res.get(i,(np.nan,0,None,None)) for res in runs.values()]
            powers = [v[0] for v in choices]
            kind = priority(*powers)
            c = choices[-1]
            assert c[1]==1 and c[2] is not None
            dbm,_,_,packet = choices[kind-1]
            assert (packet is not None)==(dbm>=-84)
            value,h = packet if packet is not None else (np.nan,np.zeros((4,64),complex))
            output.append((int(i),kind,dbm,value,h,*powers,c[2],choices[0][1],choices[1][1]))
        if start==0:
            # Independent controls: original known powers and native single through paths.
            for pool in (np.flatnonzero(np.isfinite(known)),np.flatnonzero(np.isnan(known))):
                if not len(pool):
                    continue
                group = control_block(pool)
                ctr,sg,full = [solve(group,k) for k in ("control","single","through")]
                for i,(u,v,w) in zip(group,zip(ctr,sg,full)):
                    assert np.isclose(u[0],known[i],rtol=0,atol=.01,equal_nan=True)
                    if v[1]==1 and w[1]==1 and v[2]==w[2]:
                        evidence.append([int(i),v[2],v[0],w[0]])
    path = root/"blocks"/f"{stem}.{start}.npz"
    with path.open("xb") as stream:
        np.savez_compressed(stream,**dict(zip(
            ("index","method","clean","measured","csi","dense","deep","retry1","retry2","through","hits","dense_paths","deep_paths"),
            zip(*output))))
    return dict(stem=stem,start=start,sha=digest(path),counts=counts,controls=evidence)


def launch(root,workers,pilot):
    assert __debug__ and ROOT/"runtime/diagnostics" in root.parents
    _,floors = inventory()
    root.mkdir()
    (root/"blocks").mkdir()
    jobs = [(root,k,i,ids[i:i+CHUNK]) for k,ids in floors.items() for i in range(0,len(ids),CHUNK)]
    if pilot:
        jobs = [(root,k,0,ids[:16]) for k,ids in floors.items() if len(ids)]
    save(root/"settings.json",dict(commit=commit(),config=SETTINGS,pilot=pilot,script=digest(Path(__file__))))
    print("jobs",len(jobs),flush=True)
    with ProcessPoolExecutor(workers,initializer=isolate_receivers,
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(run,j) for j in sorted(jobs,key=lambda j:-len(j[3]))]
        for f in as_completed(futures):
            r = f.result()
            k = r["stem"]+"."+str(r["start"])
            save(root/"blocks"/(k+".json"),r)
            print(k,flush=True)
    print("Complete",len(jobs),flush=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--workers",type=int,default=24)
    parser.add_argument("--pilot",action="store_true")
    args = parser.parse_args()
    launch(args.root.resolve(),args.workers,args.pilot)
