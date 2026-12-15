"""One bounded follow-up for unstable powers, retaining both disjoint ray pools."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from wifinav_ray_convergence import (BASE, PARENT, PIN, checked, collect, commit, diagnose,
                                      digest, evaluate, initialize, load, save, summarize)

SOURCE = PARENT/"converge01"
HASH = "1245b94aa54c7a18694e32b654eeb018b7779f9506bce54e5127c157e1384f18"
# Each pair is symmetric about 3M and disjoint from all previous fan sizes.
EXTRA = tuple(tuple((3_000_000+sign*k,20,2)
                    for k in range(start,1_000_000,250_000) for sign in (-1,1))
              for start in (62_500,187_500))


def decode(line):
    return [[(tuple(t),tuple(map(tuple,v)),d,complex(*g),a,b,s) for t,v,d,g,a,b,s in group]
            for group in json.loads(line)]


def main(out):
    if not __debug__ or out.parent!=PARENT:
        raise ValueError("Fresh diagnostic output required")
    import mitsuba as mi
    mi.set_variant("cuda_ad_mono_polarized")
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    assert mi.variant()=="cuda_ad_mono_polarized"
    prev = load(checked(SOURCE/"manifest.json",HASH))
    cfg = load(checked(SOURCE/"config.json",prev["config"]))
    checked(Path(__file__).with_name("wifinav_ray_convergence.py"),cfg["script"])
    assert len({s[0] for g in list(EXTRA)+cfg["groups"] for s in g})==34
    layout = load(checked(BASE/"manifest.json",PIN))
    out.mkdir()
    save(out/"config.json",dict(commit=commit(), source=HASH, layout=PIN, extra=EXTRA,
         gpu=os.environ["CUDA_VISIBLE_DEVICES"], seed=86, script=digest(Path(__file__)),
         retry="spread > 3 dB or unsupported at -75"))
    files, results = {}, []
    with TemporaryDirectory(dir=out) as tmp:
        for key, sha in prev["files"].items():
            meta = load(checked(SOURCE/(key+".json"),sha))
            raw = checked(SOURCE/(key+".jsonl"),meta["raw"]).read_text().splitlines()
            with np.load(checked(SOURCE/(key+".npz"),meta["sha"])) as z:
                ids, xyz = z["indices"], z["xyz"]
                p,n = z["powers"][:,-1],z["counts"][:,-1]
                ix = np.flatnonzero(z["uncertain"] | (z["spread"]>3))
            assert len(raw)==len(ids)
            log = []
            record = out/(key+".jsonl")
            with record.open("x") as stream:
                if len(ix):
                    scene,floor,_ = key.split(".")
                    info = load(checked(BASE/key/"result.json",layout["files"][key]))
                    name = "channel/"+scene+".geometry.json"
                    world,_ = make_scene(load(checked(BASE/key/name,info["files"][name])),Path(tmp))
                    geom = load(BASE/key/name)
                    runs = [collect(world,geom,floor,xyz[ix],spec,log) for spec in sum(EXTRA,())]
                    assert all(len(t)==len(ix) for t in runs)
                    for i, row in zip(ix,zip(*runs)):
                        old = decode(raw[i])
                        assert np.allclose(evaluate(old[0],old[1:10],old[10:])[0],p[i],rtol=0,atol=1e-8)
                        p[i],n[i] = evaluate(old[0],old[1:10]+list(row[:8]),old[10:]+list(row[8:]))
                        print(json.dumps(row,default=lambda x:[x.real,x.imag],allow_nan=False),file=stream)
            spread, flip, seen = diagnose(p,n)
            arc = out/(key+".npz")
            with arc.open("xb") as fp:
                np.savez_compressed(fp,indices=ids,xyz=xyz,powers=p,counts=n,spread=spread,
                    clean=p[:,2],uncertain=~seen|flip,flip=flip,retried=ix)
            results.append((p,n))
            save(out/(key+".json"),dict(sha=digest(arc),raw=digest(record),calls=log,retried=len(ix)))
            files[key] = digest(out/(key+".json"))
            print(key,len(ix),int(flip.sum()),flush=True)
    p,n = [np.concatenate(x) for x in zip(*results)]
    assert p.shape==(117,3) and np.isfinite(p).all() and len(files)==10
    report = summarize(p,n)
    save(out/"summary.json",report)
    save(out/"manifest.json",dict(files=files,config=digest(out/"config.json"),
                                   summary=digest(out/"summary.json")))
    print(report)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination",type=Path)
    main(cli.parse_args().destination.resolve())
