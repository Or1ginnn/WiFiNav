"""Build a separate six-interaction Val 1000 on the immutable v1 geometry."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing
from pathlib import Path
import random
import shutil

import numpy as np

from wifinav_v2_train import ROOT, PROFILE, commit, digest, load, save
from wifinav_v2_layout import BANDS
from wifinav_v2_rebuild import CHUNK, block_start, run_block, assemble, isolate_receivers

V1 = ROOT/"runtime/diagnostics/objectnav_val_navmesh5_1000_20261201"
PIN = "e371003526a719352fcee6b572ac5c0149fe20adfeb8bbfda3fe2f51a4951107"
SEED = "wifinav-v2-val1000-layout-01"
VERSION = "wifinav-v2-val1000"


def assign(counts):
    keys = sorted(counts)
    if len(keys)!=75 or sum(counts.values())!=1000:
        raise ValueError("Expected 75 floors and 1000 tasks")
    labels = [0]*22+[1]*30+[2]*23
    rng = random.Random(SEED)
    for _ in range(100000):
        rng.shuffle(labels)
        sizes = [0]*3
        for k,b in zip(keys,labels):
            sizes[b] += counts[k]
        if sizes==[300,400,300]:
            return {k:BANDS[b] for k,b in zip(keys,labels)}
    raise ValueError("No balanced layout")


def original():
    assert digest(V1/"manifest.json")==PIN
    m = load(V1/"manifest.json")
    assert len(m["scenes"])==36 and digest(PROFILE)==m["identity"]["execution_profile_sha256"]
    return m


def read_scene(rec):
    s = rec["scene"]
    for name,h in rec["files"].items():
        assert digest(V1/name)==h
    g = load(V1/f"{s}.geometry.json")
    graph = load(V1/f"{s}.navmesh_graph.json")
    assert g["split"]=="val" and g["source_ref"]==rec["source_ref"]
    assert [t["source_row"] for t in g["tasks"]]==list(range(rec["source_episodes"]))
    for t in g["tasks"]:
        a = graph["tasks"][str(t["source_row"])]
        assert a["floor"]==t["floor"]
        offset = len(graph["floors"][a["floor"]]["points"])
        ids = a["native_ids"]
        assert min(ids)>=offset
        t["native"] = [a["points"][i-offset] for i in ids]
        assert abs(np.linalg.norm(np.diff(t["native"],axis=0),axis=1).sum()-t["reference_m"])<1e-4
        assert np.allclose(np.asarray(t["native"])[[0,-1]],np.asarray(t["route_xyz"])[[0,-1]],atol=1e-4,rtol=0)
    return g


def prepare(job):
    import habitat_sim
    from build_objectnav_ap_smoke import anchor_ap_candidates
    base,rec = job
    s = rec["scene"]
    g = read_scene(rec)
    finder = habitat_sim.PathFinder()
    path = base/f"{s}.navmesh"
    shutil.copyfile(V1/path.name,path)
    h = g["source_sha256"].pop(g["navmesh"])
    assert digest(path)==h and finder.load_nav_mesh(str(path))
    g["navmesh"]=str(path.relative_to(ROOT))
    g["source_sha256"][g["navmesh"]]=h
    for name,sha in g["source_sha256"].items():
        assert digest(ROOT/name)==sha
    cfg = g["config"]
    for k in ["reference_rss_1m_dbm","loss_db_per_crossing"]:
        cfg.pop(k)
    cfg.update(scope=VERSION,rssi_grid_step_m=.1,selection_seed=SEED)
    for fid,f in g["floors"].items():
        m = f["map"]
        dims = m["height"],m["width"]
        mask = np.unpackbits(np.frombuffer(base64.b64decode(m["walkable_bits"]),dtype=np.uint8),
                             count=dims[0]*dims[1]).reshape(dims)
        assert abs(m["meters_per_pixel"]-.05)<1e-6
        prev, = f["candidates"]
        f["previous_xyz"] = prev["xyz"]
        f["ap_policy"] = "stratified_floor_anchor"
        f["candidates"] = anchor_ap_candidates(finder,m,mask,f["y"],cfg,center_ranked=True)
    for k in ["ap_floor_validation","config_sha256","execution_commit"]:
        g.pop(k)
    g.update(scope=VERSION,format=VERSION,settings=dict(cell_size=.05))
    p = base/f"{s}.pool.json"
    save(p,g)
    return s,dict(ref=g["source_ref"],rows=len(g["tasks"]),pool_sha=digest(p),source_sha=rec["geometry_sha256"])


def freeze(base,workers):
    m = original()
    counts = Counter(r["scene"]+"/"+t["floor"] for r in m["scenes"] for t in r["tasks"])
    allocation = assign(counts)
    base.mkdir()
    with ProcessPoolExecutor(workers) as pool:
        scenes = dict(pool.map(prepare,[(base,r) for r in m["scenes"]]))
    save(base/"inventory.json",dict(source=PIN,commit=commit(),profile=digest(PROFILE),seed=SEED,
         scenes=scenes,counts=counts,allocation=allocation))
    print(len(scenes),len(counts),Counter(allocation.values()),digest(base/"inventory.json"))


def layout(job):
    import drjit as dr
    from run_objectnav_ap_radio import floor_grid,physical_mesh,floor_matches,FLOOR_ALIGNMENT_TOLERANCE_M
    dr.set_thread_count(1)
    base,scene,info,allocation = job
    source = base/"grids"
    p = base/f"{scene}.pool.json"
    assert digest(p)==info["pool_sha"]
    g = load(p)
    texture = load(V1/f"{scene}.radio.json")["radio"]["floors"]
    surface = physical_mesh(ROOT/"data/scene_datasets"/g["source_ref"])[0]
    wire = dict(pool_sha=digest(p),frequency_hz=5540000000,tx_dbm=15,gate=-84,floors={})
    checks = {}
    for fid,f in g["floors"].items():
        key = scene+"/"+fid
        band = allocation[key]
        candidates = f["candidates"]
        legal = np.flatnonzero(floor_matches(surface,[a["xyz"] for a in candidates],FLOOR_ALIGNMENT_TOLERANCE_M))
        prev = f.pop("previous_xyz")
        group = [int(i) for i in np.array_split(legal,3)[BANDS.index(band)] if candidates[i]["xyz"]!=prev]
        if not group:
            raise ValueError((key,band,len(legal)))
        idx = random.Random(SEED+"/"+key).choice(group)
        f["candidates"] = [dict(candidates[idx],id="AP-01")]
        checks[fid] = dict(candidate_count=len(candidates),matched=len(legal),chosen_rank=idx+1,
            legal_rank=legal.tolist().index(idx)+1,band=band,previous_xyz=prev,seed=SEED)
        mask,step,xyz = floor_grid(f,.1)
        with (source/f"{scene}.{fid}.npz").open("xb") as file:
            np.savez(file,xyz=xyz)
        save(source/f"{scene}.{fid}.texture.json",texture[fid]["cutaway"])
        wire["floors"][fid]=dict(cells=len(xyz),shape=mask.shape,step=step,
            mask=base64.b64encode(np.packbits(mask).tobytes()).decode())
    g["ap_floor_validation"]=checks
    geom = source/f"{scene}.geometry.json"
    save(geom,g)
    wire["geometry_sha"]=digest(geom)
    save(source/f"{scene}.radio.json",wire)
    return scene,checks


def build(base,workers):
    inv = load(base/"inventory.json")
    assert inv["source"]==PIN and inv["allocation"]==assign(inv["counts"])
    grids = base/"grids"
    grids.mkdir()
    with ProcessPoolExecutor(min(20,workers),mp_context=multiprocessing.get_context("spawn")) as pool:
        checks = dict(pool.map(layout,[(base,s,v,inv["allocation"]) for s,v in inv["scenes"].items()]))
    save(grids/"layout.json",dict(checks=checks,seed=SEED,allocation=inv["allocation"],source=PIN,commit=commit()))


def generate(base,workers,tag,*,pin=PIN):
    rev = commit()
    grids = base/"grids"
    work,out = base/("blocks"+tag),base/("radio"+tag)
    work.mkdir()
    (work/"probe").mkdir()
    out.mkdir()
    for pattern in ("*.geometry.json","*.texture.json","layout.json"):
        for p in grids.glob(pattern):
            shutil.copyfile(p,out/p.name)
    jobs,probes = [],[]
    for s in load(base/"inventory.json")["scenes"]:
        w = load(grids/f"{s}.radio.json")
        assert w["geometry_sha"]==digest(out/f"{s}.geometry.json")
        for fid,f in w["floors"].items():
            n = f["cells"]
            assert n>=16
            probes.append((base,work/"probe",s,fid,block_start(s,fid,n),True,grids,(6,)))
            jobs.extend((base,work,s,fid,i,False,grids,(6,)) for i in range(0,n,CHUNK))
    print("Blocks",len(jobs),"probes",len(probes),rev,flush=True)
    with ProcessPoolExecutor(workers,initializer=isolate_receivers,mp_context=multiprocessing.get_context("spawn")) as pool:
        results = list(pool.map(run_block,probes))
        save(work/"probe.json",dict(source=pin,commit=rev,results=results))
        checks = [c for *_,rs in results for c in rs[6]["checks"].values()]
        print("Checks",len(checks),max(c["max_db"] for c in checks),
              np.sum([c["changes"] for c in checks],axis=0),flush=True)
        assert len(probes)==(75 if pin==PIN else len(load(grids/"layout.json")["allocation"]))
        assert len(checks)==4*len(probes) and all(c["max_db"]<.01 and not any(c["changes"]) for c in checks)
        left = Counter(j[2] for j in jobs)
        parts = {}
        futures = [pool.submit(run_block,j) for j in sorted(jobs,key=lambda a:-left[a[2]])]
        for fut in as_completed(futures):
            s,fid,i,result = fut.result()
            parts[s,fid,i] = result
            left[s] -= 1
            print(len(parts),s,fid,i,max(h[2] for h in result[6]["history"]),flush=True)
            if not left[s]:
                assemble(base,work,out,s,rev,parts,6,source=grids,pin=pin)
    assert commit()==rev


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("stage",choices=["freeze","layout","generate"])
    p.add_argument("--workers",type=int,default=16)
    p.add_argument("--tag",default="01")
    a=p.parse_args()
    base=a.base.resolve()
    if a.stage=="freeze":
        freeze(base,a.workers)
    elif a.stage=="layout":
        build(base,a.workers)
    else:
        generate(base,a.workers,a.tag)
