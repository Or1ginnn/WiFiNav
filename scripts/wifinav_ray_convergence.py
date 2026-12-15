"""Audit independent scene searches and preserve residual uncertainty for routing."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from wifinav_ray_union import (BASE, PIN, ROOT, GROUPS, checked, collect, commit, digest,
                                 distinct, initialize, load, power, save)

PARENT = ROOT/"runtime/diagnostics/wifinav_continuous_20261215"
SOURCE = PARENT/"union01"
HASH = "02b52d5f039e68a89cc8ba9f01c83e900ba39e2f91e6564888fa26a77c20958b"
# Disjoint interleaved fans. Same total launch cost for each half.
EXTRA = ((2125, 2875, 3125, 3875, 2375, 3625), (2250, 2750, 3250, 3750, 2625, 3375))


def partition(straight, runs):
    return straight + [r for r in distinct(sum(runs, [])) if r[6]]


def evaluate(straight, a, b):
    halves = [partition(straight, x) for x in (a,b,a+b)]
    p = [power(h) for h in halves]
    counts = [len(h)-1 for h in halves]
    return p, counts


def diagnose(p, counts):
    p = np.asarray(p)
    seen = (np.asarray(counts)[:,:2]>0).all(axis=1)
    spread = np.ptp(p,axis=1)
    flip = (p.min(axis=1)<-75) & (p.max(axis=1)>=-75)
    return spread, flip, seen


def summarize(p, n):
    spread, flip, seen = diagnose(p,n)
    return dict(total=len(p), echoes_both=int(seen.sum()), through_only=int(sum(n[:,2]==0)),
                median=float(np.median(spread)), within3=int(sum(spread<=3)),
                within5=int(sum(spread<=5)), flips=int(flip.sum()),
                supported=int(sum(seen & ~flip)))


def main(out):
    if not __debug__ or out.parent!=PARENT:
        raise ValueError("Use a fresh sibling directory")
    import mitsuba as mi
    mi.set_variant("cuda_ad_mono_polarized")
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    assert mi.variant()=="cuda_ad_mono_polarized"
    prior = load(checked(SOURCE/"manifest.json", HASH))
    cfg = load(checked(SOURCE/"config.json", prior["config"]))
    checked(Path(__file__).with_name("wifinav_ray_union.py"), cfg["script"])
    layout = load(checked(BASE/"manifest.json",PIN))
    out.mkdir()
    schedule = [group+tuple((k*1000,20,2) for k in extra) for group,extra in zip(GROUPS,EXTRA)]
    save(out/"config.json",dict(commit=commit(), source=HASH, layout=PIN, groups=schedule,
         gpu=os.environ["CUDA_VISIBLE_DEVICES"], seed=86, script=digest(Path(__file__))))
    files, results = {}, []
    with TemporaryDirectory(dir=out) as tmp:
        for key, sha in prior["files"].items():
            m = load(checked(SOURCE/(key+".json"),sha))
            with np.load(checked(SOURCE/(key+".npz"),m["sha"])) as z:
                ids, xyz, old = z["indices"], z["xyz"], z["powers"][:,9:12]
            scene, floor, _ = key.split(".")
            info = load(checked(BASE/key/"result.json", layout["files"][key]))
            name = "channel/"+scene+".geometry.json"
            g = load(checked(BASE/key/name, info["files"][name]))
            log = []
            p = np.empty((len(ids),3,3))
            n = np.empty_like(p,dtype=int)
            raw = out/(key+".jsonl")
            with raw.open("x") as stream:
                if len(ids):
                    world, _ = make_scene(g,Path(tmp))
                    trials = [collect(world,g,floor,xyz,spec,log)
                              for spec in ((0,32,16),)+schedule[0]+schedule[1]]
                    assert all(len(t)==len(ids) for t in trials)
                    for i, row in enumerate(zip(*trials)):
                        assert len(row[0])==1 and not row[0][0][6]
                        for j,k in enumerate((3,6,9)):
                            p[i,j],n[i,j] = evaluate(row[0],row[1:1+k],row[10:10+k])
                        print(json.dumps(row,default=lambda x:[x.real,x.imag],
                                         allow_nan=False),file=stream)
            assert np.allclose(p[:,0],old,rtol=0,atol=.001)
            spread, flip, seen = diagnose(p[:,-1],n[:,-1])
            # Both propagation searches must independently see a reflection.
            # Also flag any pool-to-half conflict, even if the two halves agree.
            uncertain = ~seen | flip
            results.append((p,n))
            arc = out/(key+".npz")
            with arc.open("xb") as f:
                np.savez_compressed(f, indices=ids, xyz=xyz, powers=p, counts=n, spread=spread,
                                    clean=p[:,-1,2], uncertain=uncertain, flip=flip)
            save(out/(key+".json"),dict(sha=digest(arc), raw=digest(raw), calls=log))
            files[key] = digest(out/(key+".json"))
            print(key,len(ids),int(uncertain.sum()),flush=True)
    p,n = [np.concatenate(x) for x in zip(*results)]
    assert p.shape==(117,3,3) and np.isfinite(p).all() and len(files)==10
    report = [summarize(p[:,i],n[:,i]) for i in range(3)]
    save(out/"summary.json",report)
    save(out/"manifest.json",dict(files=files, config=digest(out/"config.json"),
                                   summary=digest(out/"summary.json")))
    print(report)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path)
    main(parser.parse_args().destination.resolve())
