"""Diagnostic only. Keep both original polylines; query straight transmission at missing cells."""
import argparse
from pathlib import Path

import numpy as np

from wifinav_v2_train import digest, load, save, commit
from wifinav_v2_routes import STEPS, Field, samples, profile
from probe_wifinav_v2_missing import NEW, OLD


def selected(field,nodes):
    edges=[(i,i+1) for i in range(len(nodes)-1)]
    mid=samples(nodes,edges,STEPS[0])[0]
    ids=field.tree.query(mid[:,[0,2]])[1]
    return np.unique(ids[np.isnan(field.db[ids])])


def run(base,out,scene):
    import drjit as dr
    from audit_objectnav_ap_receiver import simulate, WAVELENGTH, make_scene
    dr.set_thread_count(2)
    scratch=out/scene
    scratch.mkdir()
    report=dict(commit=commit(),scene=scene,layouts={},depth=9,specular=False,only_missing=True)
    sides=np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    for label,source,expected in [("mixed","audit_mix01",NEW),("center","audit01",OLD)]:
        manifest=base/source/"manifest.json"
        assert digest(manifest)==expected
        m=load(manifest)
        rec,=[r for r in m["scenes"] if r["scene"]==scene]
        def read(directory,suffix):
            p=base/directory/f"{scene}.{suffix}.json"
            assert digest(p)==rec["files"][str(p.relative_to(base))]
            return load(p)
        g=read(m["radio_dir"],"geometry")
        wire=read(m["radio_dir"],"radio")
        routes=read(m["routes_dir"],"routes")
        if label=="mixed":
            world,structure=make_scene(g,scratch)
        current=report["layouts"][label]=dict(tasks={},floors={})
        for fid,f in g["floors"].items():
            path=base/m["radio_dir"]/f"{scene}.{fid}.npz"
            field=Field(path,wire["floors"][fid])
            traces={}
            points=routes["floors"][fid]["points"]
            for task in g["tasks"]:
                if task["floor"]!=fid:
                    continue
                row=str(task["source_row"])
                info=routes["tasks"][row]
                solution=info["solutions"][0]
                nodes=np.asarray(points+info["local"])[solution["path"]]
                assert profile(field,nodes,STEPS[0])==solution["radio"]
                traces[row]=nodes
            ids=np.unique(np.concatenate([selected(field,nodes) for nodes in traces.values()]))
            with np.load(path) as data:
                positions=data["xyz"][ids]
            evidence=[]
            for start in range(0,len(ids),128):
                rx=positions[start:start+128]
                item=dict(case=f"probe/{scene}/{fid}/{start}",floor=fid)
                _,_,ev=simulate(world,structure,g,item,rx,np.broadcast_to(sides,(len(rx),4,2)),
                                max_interactions=9,specular=False,deterministic=True,
                                consolidate_rays=True,diagnostic=True)
                evidence.extend(ev)
            assert len(ids)==len(evidence)
            db=np.array([e["clean_dbm"] for e in evidence],dtype=float)
            assert np.isnan(field.db[ids]).all()
            field.db[ids]=db
            with (scratch/f"{label}.{fid}.npz").open("xb") as file:
                np.savez_compressed(file,ids=ids,db=db)
            current["floors"][fid]=dict(cells=len(ids),solved=int(np.isfinite(db).sum()),
                     below=int((db<-84).sum()),above_severe=int((db>=-75).sum()))
            for row,nodes in traces.items():
                old=routes["tasks"][row]["solutions"][0]["radio"]
                new=profile(field,nodes,STEPS[0])
                assert new["longest"]<=old["longest"]+1e-8 and new["no_path"]<=old["no_path"]+1e-8
                current["tasks"][row]=dict(before=old["longest"],after=new["longest"],
                        missing_before=old["no_path"],missing_after=new["no_path"])
            print(scene,label,fid,len(ids),int(np.isfinite(db).sum()),flush=True)
    save(out/f"{scene}.json",report)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("out")
    p.add_argument("scene")
    args=p.parse_args()
    run(args.base,args.base/args.out,args.scene)
