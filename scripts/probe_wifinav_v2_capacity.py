"""Disentangle path storage, receiver batching and material sampling on identical coordinates."""
from pathlib import Path
import argparse

import numpy as np
from probe_wifinav_v2_missing import block_start, NEW, SEED
from wifinav_v2_train import load, save, digest, commit

# depth, shot rays, path buffer, specular, batch size
TESTS={"transmit3":(3,50000,50000,False,128),"transmit9":(9,50000,50000,False,128),
       "limit4":(3,50000,200000,True,128),"both4":(3,200000,200000,True,128),
       "depth6_limit4":(6,50000,200000,True,128),"batch16":(3,50000,50000,True,16)}


def probe(base,out,scene):
    import drjit as dr
    from audit_objectnav_ap_receiver import make_scene, simulate, WAVELENGTH
    dr.set_thread_count(2)
    folder=out/scene
    folder.mkdir()
    result=dict(scene=scene,commit=commit(),seed=SEED,tests=TESTS,layouts={"mixed":{}})
    sides=np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    manifest=base/"audit_mix01"/"manifest.json"
    assert digest(manifest)==NEW
    m=load(manifest)
    rec,=[r for r in m["scenes"] if r["scene"]==scene]
    radio=base/m["radio_dir"]
    path=radio/f"{scene}.geometry.json"
    assert digest(path)==rec["files"][str(path.relative_to(base))]
    g=load(path)
    world,structure=make_scene(g,folder)
    for fid in g["floors"]:
        file=radio/f"{scene}.{fid}.npz"
        assert digest(file)==rec["files"][str(file.relative_to(base))]
        with np.load(file) as d:
            xyz=d["xyz"]
        start=block_start(scene,fid,len(xyz))
        rx=xyz[start:start+128]
        item=result["layouts"]["mixed"][fid]=dict(start=start,experiments={})
        for key,(depth,n,limit,specular,size) in TESTS.items():
            evidence=[]
            for i in range(0,len(rx),size):
                case=dict(case=f"train-v2/{g['source_ref']}/{fid}/{start+i}",floor=fid)
                pts=rx[i:i+size]
                _,_,ev=simulate(world,structure,g,case,pts,np.broadcast_to(sides,(len(pts),4,2)),
                    max_interactions=depth,ray_samples=n,specular=specular,deterministic=True,
                    consolidate_rays=True,diagnostic=True,path_limit=limit)
                evidence.extend(ev)
            assert len(evidence)==len(rx)
            item["experiments"][key]=evidence
            print(scene,fid,key,len(rx),sum(e["clean_dbm"] is None for e in evidence),flush=True)
    save(out/f"{scene}.json",result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("out")
    p.add_argument("scene")
    a=p.parse_args()
    probe(a.base,a.base/a.out,a.scene)
