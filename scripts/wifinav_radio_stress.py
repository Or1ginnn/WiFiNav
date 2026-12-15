"""Two independent budgets on every primary miss, with conservative gate flags."""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from wifinav_radio_repair import (BASE, PIN, ROOT, THROUGH, checked, commit, digest,
                                  initialize, load, retry, save)

PARENT = ROOT/"runtime/diagnostics/wifinav_radio_repair_20261215"
PINS = {"run01":"4d09d466904b63409b17a1740ea408133eea29b4d2b0ac9ef307f43f68119bf9",
        "run02":"f007d26846806796cdb0f3af1b012f6ba7f94e2fcd2f5bbd12dae72729941867"}
CHECKS = (("stress3M", 3_000_000, 20, 2, 1_200_000),
          ("stress1M5", 1_500_000, 16, 4, 1_200_000))
GATES = (-84, -75, -67)


def review(method, original, trials):
    """Never vote with direct-only values. Preserve input; annotate disagreements."""
    if (trials.shape != (len(method), 2) or method.shape != original.shape
            or not np.isfinite(original).all() or np.isinf(trials).any()
            or not np.isin(method, np.arange(2, THROUGH+1)).all()):
        raise ValueError("Expected finite repairs and two independent checks")
    direct = method == THROUGH
    evidence = np.column_stack((np.where(direct, np.nan, original), trials))
    valid = np.isfinite(evidence)
    count = valid.sum(axis=1)
    low = np.where(valid, evidence, np.inf).min(axis=1)
    high = np.where(valid, evidence, -np.inf).max(axis=1)
    unstable = np.column_stack([(low < gate) & (high >= gate) for gate in GATES])
    supported = (count >= 2)[:,None] & ~unstable
    # Stage 0 keeps an existing search result, 1/2 supersede a direct estimate
    # only when the new search yields a path, 3 is explicitly through-only.
    stage = np.where(direct, np.where(valid[:,1], 1, np.where(valid[:,2], 2, 3)), 0)
    best = np.choose(stage, [original, trials[:,0], trials[:,1], original])
    spread = np.where(count >= 2, high-low, np.nan)
    return dict(stage=stage, clean=best, votes=count, unstable=unstable,
                supported=supported, spread=spread)


def report(r):
    count = r["votes"]
    return dict(total=len(count), stage=np.bincount(r["stage"], minlength=4).tolist(),
                votes=np.bincount(count, minlength=4).tolist(),
                flips=r["unstable"].sum(axis=0).tolist(),
                supported=r["supported"].sum(axis=0).tolist(),
                within3=int((r["spread"]<=3).sum()), within5=int((r["spread"]<=5).sum()),
                above=[int(np.sum((r["stage"]!=3) & (r["clean"]>=k))) for k in GATES])


def main(out):
    if not __debug__ or ROOT/"runtime/diagnostics" not in out.parents:
        raise ValueError("Fresh project output directory required")
    import mitsuba as mi
    mi.set_variant("cuda_ad_mono_polarized")
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    assert mi.variant() == "cuda_ad_mono_polarized"
    parents = {}
    for name, pin in PINS.items():
        manifest = load(checked(PARENT/name/"manifest.json", pin))
        cfg = load(checked(PARENT/name/"config.json",manifest["config"]))
        checked(Path(__file__).with_name("wifinav_radio_repair.py"), cfg["script"])
        checked(Path(__file__).with_name("wifinav_radio_fast.py"), cfg["primary"])
        parents[name] = manifest["files"]
    assert parents["run01"].keys() == parents["run02"].keys()
    layout = load(checked(BASE/"manifest.json", PIN))
    out.mkdir()
    save(out/"config.json",dict(commit=commit(), hashes=PINS, schedule=CHECKS, gates=GATES,
          script=digest(Path(__file__)), gpu=os.environ["CUDA_VISIBLE_DEVICES"], seed=86))
    collected, files = [], {}
    with TemporaryDirectory(dir=out) as tmp:
        for key in parents["run01"]:
            data = []
            for name, pins in parents.items():
                meta = load(checked(PARENT/name/(key+".json"), pins[key]))
                with np.load(checked(PARENT/name/(key+".npz"), meta["sha"])) as a:
                    data.append(dict(a))
            d, other = data
            assert all(np.array_equal(d[k], other[k], equal_nan=True) for k in d)
            ix = np.flatnonzero(d["method"]!=1)
            scene, floor, _ = key.split(".")
            info = load(checked(BASE/key/"result.json", layout["files"][key]))
            file = "channel/"+scene+".geometry.json"
            g = load(checked(BASE/key/file, info["files"][file]))
            log = []
            trials = np.empty((len(ix),2,2))
            if len(ix):
                world, structure = make_scene(g, Path(tmp))
                for i, spec in enumerate(CHECKS):
                    trials[:, i] = retry(world, structure, g, floor, d["xyz"][ix], spec, log)
            result = review(d["method"][ix], d["clean"][ix], trials[:,:,0])
            final = d["clean"].copy()
            final[ix] = result["clean"]
            assert np.isfinite(final).all()
            assert np.array_equal(final[d["method"]!=THROUGH], d["clean"][d["method"]!=THROUGH])
            collected.append(result)
            arc = out/(key+".npz")
            with arc.open("xb") as stream:
                np.savez_compressed(stream, indices=d["indices"], xyz=d["xyz"], final=final,
                    reviewed_indices=ix, trials=trials, original_method=d["method"], **result)
            save(out/(key+".json"), dict(sha=digest(arc), stats=report(result), calls=log))
            files[key] = digest(out/(key+".json"))
            print(key, report(result), flush=True)
    stats = report({k: np.concatenate([r[k] for r in collected]) for k in collected[0]})
    assert stats["total"] == 117 and len(files)==10
    save(out/"summary.json",stats)
    save(out/"manifest.json",dict(config=digest(out/"config.json"), files=files,
                                 summary=digest(out/"summary.json")))
    print(stats, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    main(cli.parse_args().destination.resolve())
