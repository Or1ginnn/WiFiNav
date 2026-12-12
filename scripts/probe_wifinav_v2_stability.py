"""Test for convergence on the first 16 already audited receivers of every mixed-layout floor."""
import argparse
from pathlib import Path
import numpy as np
from wifinav_v2_train import load, save, digest, commit
from probe_wifinav_v2_missing import NEW, block_start

CASES={"cap400":(3,400000),"cap800":(3,800000),"depth6_cap400":(6,400000)}


def run(base,out,scene):
    import drjit as dr
    from audit_objectnav_ap_receiver import make_scene,simulate,WAVELENGTH
    from sionna.rt import PathSolver
    from unittest.mock import patch
    dr.set_thread_count(2)
    folder=out/scene
    folder.mkdir()
    manifest=base/"audit_mix01/manifest.json"
    assert digest(manifest)==NEW
    m=load(manifest)
    files=next(s["files"] for s in m["scenes"] if s["scene"]==scene)
    def checked(suffix):
        file=base/m["radio_dir"]/(scene+suffix)
        assert digest(file)==files[str(file.relative_to(base))]
        return file
    g=load(checked(".geometry.json"))
    world,structure=make_scene(g,folder)
    result=dict(commit=commit(),scene=scene,floors={},cases=CASES)
    sides=np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    # Observe the count immediately before candidate validation, without changing the buffer.
    counts=[]
    class CountedSolver(PathSolver):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            validate=self._image_method
            def record(*a,**kw):
                counts.append(int(kw["paths"].buffer_size))
                return validate(*a,**kw)
            self._image_method=record
    for fid in g["floors"]:
        with np.load(checked(f".{fid}.npz")) as arr:
            xyz=arr["xyz"]
        start=block_start(scene,fid,len(xyz))
        rx=xyz[start:start+16]
        item=result["floors"][fid]=dict(start=start,experiments={})
        for key,(depth,cap) in CASES.items():
            case=dict(case=f"train-v2/{g['source_ref']}/{fid}/{start}",floor=fid)
            counts.clear()
            with patch("sionna.rt.PathSolver",CountedSolver):
                _,_,ev=simulate(world,structure,g,case,rx,np.broadcast_to(sides,(len(rx),4,2)),
                                max_interactions=depth,path_limit=cap,deterministic=True,
                                consolidate_rays=True,diagnostic=True)
            count,=counts
            assert len(ev)==16
            item["experiments"][key]=dict(retained=count,values=[r["clean_dbm"] for r in ev])
            print(scene,fid,key,count,flush=True)
    save(out/f"{scene}.json",result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("out")
    p.add_argument("scene")
    a=p.parse_args()
    run(a.base,a.base/a.out,a.scene)
