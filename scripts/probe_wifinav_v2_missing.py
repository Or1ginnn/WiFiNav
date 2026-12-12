"""Controlled propagation diagnostics on immutable paired Train 500 fields."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path

import numpy as np

from wifinav_v2_train import load, save, commit, digest
from wifinav_v2_layout import OLD

NEW = "2b001e3ece9dcd49ab74fd0144cd7cdb9480092113dfe7324ad25b5cf0d4debd"
SEED = "train500-fixed-channel-probe-01"
# Only the number of shot rays changes in the sampling test. The 50k buffer stays fixed.
TESTS = {"base":(3,50000,True),"depth6":(6,50000,True),"rays4":(3,200000,True),
         "transmit6":(6,50000,False),"depth9":(9,50000,True)}


def block_start(scene, floor, size):
    h=sha256(f"{SEED}/{scene}/{floor}".encode()).digest()
    return (int.from_bytes(h[:8],"big") % max(1,size//128))*128


def geometry(structure,g,fid,xyz):
    from run_objectnav_ap_radio import habitat_to_glb
    from run_rss_multiwall_pilot import merge_hits,mesh_hits
    cfg=g["config"]
    tx=habitat_to_glb([g["floors"][fid]["candidates"][0]["xyz"]],cfg["ap_height_above_floor_m"])
    rx=habitat_to_glb(xyz,cfg["rx_height_above_floor_m"])
    hits,_=mesh_hits(structure.scene,structure.tags,np.broadcast_to(tx,rx.shape),rx,
                     cfg["ray_epsilon_m"],cfg["max_hits_per_ray"])
    return (np.array([len(v) for v in hits]),
            np.array([len(merge_hits(v,cfg["merge_distance_m"])) for v in hits]))


def probe(base,out,scene):
    import drjit as dr
    from audit_objectnav_ap_receiver import make_scene, simulate, WAVELENGTH
    dr.set_thread_count(2)
    folder=out/scene
    folder.mkdir()
    result=dict(scene=scene,commit=commit(),seed=SEED,tests=TESTS,layouts={})
    sides=np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    for label,source,expected in [("mixed","audit_mix01",NEW),("center","audit01",OLD)]:
        manifest=base/source/"manifest.json"
        assert digest(manifest)==expected
        m=load(manifest)
        rec,=[r for r in m["scenes"] if r["scene"]==scene]
        radio=base/m["radio_dir"]
        path=radio/f"{scene}.geometry.json"
        assert digest(path)==rec["files"][str(path.relative_to(base))]
        g=load(path)
        if label=="mixed":
            world,structure=make_scene(g,folder)
        data=result["layouts"][label]={}
        for fid in g["floors"]:
            file=radio/f"{scene}.{fid}.npz"
            assert digest(file)==rec["files"][str(file.relative_to(base))]
            with np.load(file) as arrays:
                xyz,db=arrays["xyz"],arrays["clean"]
                assert np.array_equal(arrays["receipt"],db>=-84)
            raw,groups=geometry(structure,g,fid,xyz)
            missing=np.isnan(db)
            with (folder/f"{label}.{fid}.npz").open("xb") as f:
                np.savez_compressed(f,hits=raw,groups=groups,missing=missing)
            item=data[fid]=dict(size=len(db),missing=int(missing.sum()),
                histogram=Counter(f"{x},{y},{int(z)}" for x,y,z in zip(raw,groups,missing)))
            if label=="center":
                continue
            start=block_start(scene,fid,len(xyz))
            run=slice(start,start+128)
            rx=xyz[run]
            case=dict(case=f"train-v2/{g['source_ref']}/{fid}/{start}", floor=fid)
            item.update(start=start,hits=raw[run].tolist(),groups=groups[run].tolist(),
                        original=[None if np.isnan(x) else float(x) for x in db[run]],experiments={})
            for key,(depth,n,specular) in TESTS.items():
                _,_,ev=simulate(world,structure,g,case,rx,np.broadcast_to(sides,(len(rx),4,2)),
                    max_interactions=depth,ray_samples=n,specular=specular,deterministic=True,
                    consolidate_rays=True,diagnostic=True)
                assert len(ev)==len(rx)
                item["experiments"][key]=ev
                print(scene,fid,key,len(rx),sum(e["clean_dbm"] is None for e in ev),flush=True)
    save(out/f"{scene}.json",result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("out")
    p.add_argument("scene")
    opt=p.parse_args()
    probe(opt.base,opt.base/opt.out,opt.scene)
