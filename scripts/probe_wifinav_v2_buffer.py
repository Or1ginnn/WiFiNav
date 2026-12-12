"""Measure Sionna RT 2.2's retained candidate counts before physical path validation."""
import argparse
from pathlib import Path
import numpy as np

from wifinav_v2_train import save, load, commit, digest
from probe_wifinav_v2_missing import NEW, block_start


def run(base,out,scene):
    import drjit as dr
    from audit_objectnav_ap_receiver import make_scene, TX_DBM
    from run_objectnav_ap_radio import habitat_to_glb
    from sionna.rt import Receiver, Transmitter
    from sionna.rt.path_solvers.sb_deterministic import SBDeterministicCandidateGenerator
    dr.set_thread_count(2)
    path=base/"audit_mix01/manifest.json"
    assert digest(path)==NEW
    m=load(path)
    files=next(r["files"] for r in m["scenes"] if r["scene"]==scene)
    def checked(suffix):
        file=base/m["radio_dir"]/(scene+suffix)
        assert digest(file)==files[str(file.relative_to(base))]
        return file
    g=load(checked(".geometry.json"))
    scratch=out/scene
    scratch.mkdir()
    world,_=make_scene(g,scratch)
    result=dict(scene=scene,commit=commit(),floors={})
    for fid,f in g["floors"].items():
        with np.load(checked(f".{fid}.npz")) as arr:
            xyz=arr["xyz"]
        start=block_start(scene,fid,len(xyz))
        tx=habitat_to_glb([f["candidates"][0]["xyz"]],g["config"]["ap_height_above_floor_m"])[0]
        world.add(Transmitter(name="transmitter",position=tx.tolist(),power_dbm=TX_DBM))
        rx=habitat_to_glb(xyz[start:start+128],g["config"]["rx_height_above_floor_m"])
        records=result["floors"][fid]={}
        for k,size,cap in [("base",128,50000),("limit4",128,200000),("batch16",16,50000)]:
            counts=records[k]=[]
            for j in range(0,len(rx),size):
                pts=rx[j:j+size]
                for i,p in enumerate(pts):
                    world.add(Receiver(name=f"rx-{i}",position=p.tolist()))
                world.all_set(radio_map=False)
                s=world.sources(True,True)[0]
                t=world.targets(True,True)[0]
                dr.make_opaque(s,t)
                buf=SBDeterministicCandidateGenerator()(mi_scene=world.mi_scene,src_positions=s,tgt_positions=t,
                    samples_per_src=50000,max_num_paths_per_src=cap,max_depth=3,los=True,
                    specular_reflection=True,diffuse_reflection=False,refraction=True,
                    diffraction=False,edge_diffraction=False,seed=86)
                buf.schedule()
                dr.eval()
                buf.shrink()
                counts.append(int(buf.buffer_size))
                for i in range(len(pts)):
                    world.remove(f"rx-{i}")
        world.remove("transmitter")
        print(scene,fid,records,flush=True)
    save(out/f"{scene}.json",result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("out")
    p.add_argument("scene")
    a=p.parse_args()
    run(a.base,a.base/a.out,a.scene)
