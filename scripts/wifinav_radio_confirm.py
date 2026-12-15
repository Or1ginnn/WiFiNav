"""One bounded confirmation pass on all sites with fewer than two solved budgets."""
import argparse
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import numpy as np

from wifinav_radio_stress import (BASE, GATES, PARENT, PIN, ROOT, checked, commit,
                                    digest, initialize, load, retry, save)

CONFIRM = (("confirm4M", 4_000_000, 20, 1, 1_200_000),
           ("confirm2M5", 2_500_000, 20, 2, 1_200_000))
SOURCE = PARENT / "stress01"
HASH = "cbfe8346b9de592cc86368ff411d46c6b0585b41461fbb62de897ca0309bc137"


def confirm(prior, extra):
    """Retain all earlier conflicts. Do not change a valid search by voting."""
    n = prior["votes"]
    ids = np.flatnonzero(n < 2)
    if extra.shape != (len(ids), 2) or np.isinf(extra).any():
        raise ValueError("Invalid confirmation output")
    counts, power = n.copy(), prior["clean"].copy()
    unstable = prior["unstable"].copy()
    values = np.column_stack((np.where(n[ids] > 0, power[ids], np.nan), extra))
    known = np.isfinite(values)
    counts[ids] = known.sum(axis=1)
    first = values[np.arange(len(ids)), known.argmax(axis=1)]
    power[ids] = np.where(counts[ids] > 0, first, power[ids])
    for j, gate in enumerate(GATES):
        unstable[ids,j] |= (values < gate).any(axis=1) & (values >= gate).any(axis=1)
    supported = (counts >= 2)[:,None] & ~unstable
    return dict(extra_positions=ids, extra=extra, clean=power, votes=counts,
                supported=supported, unstable=unstable)


def main(out):
    if not __debug__ or ROOT/"runtime/diagnostics" not in out.parents:
        raise ValueError("Fresh project output required")
    import mitsuba as mi
    mi.set_variant("cuda_ad_mono_polarized")
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    assert mi.variant() == "cuda_ad_mono_polarized"
    source = load(checked(SOURCE/"manifest.json", HASH))
    cfg = load(checked(SOURCE/"config.json",source["config"]))
    checked(Path(__file__).with_name("wifinav_radio_stress.py"),cfg["script"])
    layout = load(checked(BASE/"manifest.json", PIN))
    out.mkdir()
    save(out/"config.json",dict(commit=commit(), source=HASH, schedule=CONFIRM, gates=GATES,
          script=digest(Path(__file__)), gpu=os.environ["CUDA_VISIBLE_DEVICES"], seed=86))
    files, results = {}, []
    with TemporaryDirectory(dir=out) as tmp:
        for key, sha in source["files"].items():
            info = load(checked(SOURCE/(key+".json"),sha))
            with np.load(checked(SOURCE/(key+".npz"),info["sha"])) as z:
                d = dict(z)
            ix = d["reviewed_indices"]
            sites = ix[d["votes"] < 2]
            extra = np.empty((len(sites),2,2))
            log = []
            if len(sites):
                scene, floor, _ = key.split(".")
                meta = load(checked(BASE/key/"result.json",layout["files"][key]))
                name = "channel/"+scene+".geometry.json"
                g = load(checked(BASE/key/name,meta["files"][name]))
                world, structure = make_scene(g,Path(tmp))
                for j,spec in enumerate(CONFIRM):
                    extra[:,j] = retry(world,structure,g,floor,d["xyz"][sites],spec,log)
            result = confirm(d, extra[:,:,0])
            final = d["final"].copy()
            final[ix] = result["clean"]
            keep = np.ones(len(final),bool)
            keep[ix[d["votes"]==0]] = False
            assert np.array_equal(final[keep], d["final"][keep]) and np.isfinite(final).all()
            results.append(result)
            arc = out/(key+".npz")
            with arc.open("xb") as stream:
                np.savez_compressed(stream, indices=d["indices"], xyz=d["xyz"], final=final,
                     reviewed_indices=ix, extra_paths=extra[:,:,1], **result)
            save(out/(key+".json"),dict(sha=digest(arc),calls=log))
            files[key] = digest(out/(key+".json"))
            print(key,len(sites),flush=True)
    votes = np.concatenate([r["votes"] for r in results])
    supported = np.concatenate([r["supported"] for r in results])
    unstable = np.concatenate([r["unstable"] for r in results])
    assert len(votes)==117 and sum(len(r["extra"]) for r in results)==15
    summary = dict(votes=np.bincount(votes,minlength=4).tolist(),
        supported=supported.sum(axis=0).tolist(),flips=unstable.sum(axis=0).tolist(),
        any_flip=int(unstable.any(axis=1).sum()))
    save(out/"summary.json",summary)
    save(out/"manifest.json",dict(config=digest(out/"config.json"),files=files,
                                  summary=digest(out/"summary.json")))
    print(summary,flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    main(p.parse_args().out.resolve())
