"""Recompute the first receiver block on each pilot floor in a new process."""
from pathlib import Path
import argparse

import numpy as np

from wifinav_v2_train import load, save, commit, digest
from wifinav_v2_radio import simulate_floor, make_scene


def replay_repair(world,structure,g,fid,original,depth):
    """Resample head and tail batches, including receivers off the 128-cell seed boundary."""
    from wifinav_v2_rebuild import solve, BATCH
    points = original["xyz"]
    report = []
    for start in sorted({0,((len(points)-1)//BATCH)*BATCH}):
        history = []
        xyz = points[start:start+BATCH]
        rows = solve(world,structure,g,fid,xyz,start,depth,history)
        clean = np.asarray([r[0] for r in rows],dtype=float)
        measured = np.asarray([r[1] for r in rows],dtype=float)
        csi = np.zeros((len(xyz),4,64),dtype=np.complex64)
        for j,(_,_,h) in enumerate(rows):
            if h is not None:
                csi[j]=h
        chunk = slice(start,start+len(xyz))
        a = original["clean"][chunk]
        assert np.array_equal(np.isnan(clean),np.isnan(a))
        assert all(np.array_equal(clean>=t,a>=t) for t in (-84,-75,-67))
        assert np.array_equal(np.isfinite(measured),original["receipt"][chunk])
        stats = dict(start=start,size=len(xyz),history=history)
        for key,values in (("clean",clean),("measured",measured),("csi",csi)):
            ref=original[key][chunk]
            stats[key+"_exact"] = bool(np.array_equal(values,ref,equal_nan=True))
            stats[key+"_delta"] = float(np.max(abs(ref-values)[np.isfinite(ref)],initial=0))
            assert stats[key+"_delta"] < (1e-7 if key=="csi" else .01)
        report.append(stats)
    return report


def run(base, audit, out, scene):
    import drjit as dr
    dr.set_thread_count(2)
    manifest = load(audit/"manifest.json")
    rec, = [r for r in manifest["scenes"] if r["scene"]==scene]
    propagation = rec.get("propagation",{})
    if propagation.get("repair"):
        from wifinav_v2_rebuild import isolate_receivers
        isolate_receivers()
        assert dr.thread_count()==1
    wireless = base/manifest["radio_dir"]
    geom = wireless/f"{scene}.geometry.json"
    assert digest(geom)==rec["files"][str(geom.relative_to(base))]
    g = load(geom)
    scratch = out/scene
    scratch.mkdir()
    world,structure = make_scene(g,scratch)
    report = dict(commit=commit(), manifest=digest(audit/"manifest.json"), scene=scene, floors={})
    for fid in g["floors"]:
        source = wireless/f"{scene}.{fid}.npz"
        assert digest(source)==rec["files"][str(source.relative_to(base))]
        sample = scratch/f"{fid}.npz"
        with np.load(source) as original:
            if propagation.get("repair"):
                report["floors"][fid]=replay_repair(world,structure,g,fid,original,propagation["depth"])
                continue
            meta = simulate_floor(world,structure,g,fid,original["xyz"][:128],sample)
            with np.load(sample) as repeat:
                match = {k:bool(np.array_equal(repeat[k],original[k][:128],equal_nan=True)) for k in original.files}
                meta["match"] = match
                meta["changed_receipt"] = int(np.sum(repeat["receipt"] != original["receipt"][:128]))
            report["floors"][fid]=meta
    save(out/f"{scene}.json",report)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("audit")
    p.add_argument("out")
    p.add_argument("scene")
    a=p.parse_args()
    run(a.base,a.base/a.audit,a.base/a.out,a.scene)
