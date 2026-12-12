"""Recompute the first receiver block on each pilot floor in a new process."""
from pathlib import Path
import argparse

import numpy as np

from wifinav_v2_train import load, save, commit, digest
from wifinav_v2_radio import simulate_floor, make_scene


def run(base, audit, out, scene):
    import drjit as dr
    dr.set_thread_count(2)
    manifest = load(audit/"manifest.json")
    rec, = [r for r in manifest["scenes"] if r["scene"]==scene]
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
