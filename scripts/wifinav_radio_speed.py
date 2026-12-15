"""Paired single-GPU timing. No changes to any existing radio field or labels."""
import argparse
from pathlib import Path
import os
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np

from wifinav_v2_train import ROOT, commit, digest, load, save
from wifinav_radio_fast import primary, initialize, CAP, BATCH, CASE, RAYS, DEPTH, WIDE

BASE = ROOT / "runtime/diagnostics/wifinav_ap160_20261214/routes01"
PIN = "53440979f8e89f1ff49f9c631574a990db9efb840fe3cd41a1c81a373bf76b5e"
MODES = ("original", "reference", "fast", "repeat", "original_repeat")
GATES = (-84, -75, -67)


def ordered(paths):
    """For the slow control, reorder only the ray dimension before legacy simulate."""
    valid = np.asarray(paths.valid)
    if not valid.size:
        return paths
    rx = np.asarray(paths._rx_ind)
    permutation = np.tile(np.arange(valid.shape[-1]), (len(valid), 1))
    # The ray buffer is ordered by generation. Slots in the dense GPU output
    # are assigned by atomic increments, which can change the tie order.
    seen = np.zeros(len(valid), int)
    slots = np.asarray(paths._path_ind)
    if rx.shape != slots.shape:
        raise ValueError("Invalid receiver scatter")
    for target, col in zip(rx, slots):
        permutation[target, seen[target]] = col
        seen[target] += 1
    if not np.array_equal(seen, valid.sum(axis=(1, 2))):
        raise ValueError("Reference scatter layout changed")

    def move(value, receiver=0, last=-1):
        a = np.asarray(value)
        view = [1] * a.ndim
        view[receiver], view[last] = permutation.shape
        return np.take_along_axis(a, permutation.reshape(view), axis=last)

    return SimpleNamespace(a=tuple(move(x) for x in paths.a), valid=move(valid),
                           theta_r=move(paths.theta_r), phi_r=move(paths.phi_r),
                           tau=move(paths.tau), vertices=move(paths.vertices, 1, -2),
                           interactions=move(paths.interactions, 1))


def baseline(world, structure, geom, floor, xyz, history, stable):
    from sionna.rt import PathSolver
    from audit_objectnav_ap_receiver import WAVELENGTH, simulate
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]]) * WAVELENGTH / 4

    class Control(PathSolver):
        def __call__(self, *args, **kwargs):
            value = super().__call__(*args, **kwargs)
            return ordered(value) if stable else value

    def batch(points):
        log = []
        _, _, obs = simulate(world, structure, geom, dict(floor=floor, case=CASE), points,
            np.broadcast_to(sides, (len(points),4,2)), max_interactions=DEPTH,
            deterministic=True, consolidate_rays=True, ray_samples=RAYS, path_limit=CAP,
            candidate_counts=log, solver=Control(deterministic=True))
        count, = log
        history.append((len(points), count))
        if count >= CAP:
            if len(points) == 1:
                raise ValueError("Saturated reference singleton")
            return [v for part in np.array_split(points, 2) for v in batch(part)]
        return [(x["clean_dbm"], x["paths"]) for x in obs]

    return [v for j in range(0, len(xyz), BATCH) for v in batch(xyz[j:j+BATCH])]


def sample(n, seed, batches=20):
    # Uniform sampling without replacement of aligned contiguous 16-site blocks.
    blocks = np.random.default_rng(seed).choice(n//BATCH, batches, replace=False)
    return (blocks[:, None]*BATCH + np.arange(BATCH)).ravel()


def compare(a, b):
    if a.shape != b.shape or np.isinf(a).any() or np.isinf(b).any():
        raise ValueError("Incompatible trials")
    x, y = a[:, 0], b[:, 0]
    common = np.isfinite(x) & np.isfinite(y)
    delta = np.abs(x[common]-y[common])
    return dict(missing_change=int(np.count_nonzero(np.isnan(x) != np.isnan(y))),
                path_change=int(np.count_nonzero(a[:, 1] != b[:, 1])),
                above_001=int(np.count_nonzero(delta > .01)),
                max_db=float(delta.max(initial=0)),
                flips=[int(np.count_nonzero(((x < k) != (y < k)) & common)) for k in GATES])


def main(dest):
    import mitsuba as mi
    mi.set_variant("cuda_ad_mono_polarized")
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_val_complete import checked
    import drjit as dr
    if mi.variant() != "cuda_ad_mono_polarized" or not __debug__:
        raise RuntimeError("Expected a CUDA worker with validation on")
    if ROOT/"runtime/diagnostics" not in dest.parents:
        raise ValueError("Use a new directory under runtime/diagnostics")
    manifest = load(checked(BASE/"manifest.json", PIN))
    floors = load(checked(BASE/"summary.json", manifest["summary"]))["floors"]
    dest.mkdir()
    config = dict(commit=commit(), source=PIN, gpu=os.environ["CUDA_VISIBLE_DEVICES"],
                  seed=86, sample_seed=8615, depth=DEPTH, rays=RAYS, cap=CAP, wide=WIDE,
                  batch=BATCH, blocks=20, gates=GATES, modes=MODES, case=CASE,
                  fast_sha=digest(Path(__file__).with_name("wifinav_radio_fast.py")),
                  script_sha=digest(Path(__file__)))
    save(dest/"config.json", config)
    all_results = {k: [] for k in MODES}
    files = {}
    elapsed = dict.fromkeys(MODES, 0.)
    total_calls = dict.fromkeys(MODES, 0)
    with TemporaryDirectory(dir=dest) as tmp:
        for i, f in enumerate(floors):
            stem = f["stem"]
            scene, floor = stem.split(".")
            name = stem + ".%02d" % (1 + f["selected"])
            folder = BASE/name
            meta = load(checked(folder/"result.json", manifest["files"][name]))

            def source(fn):
                return checked(folder/"channel"/fn, meta["files"]["channel/"+fn])

            geom = load(source(scene+".geometry.json"))
            with np.load(source(stem+".npz")) as data:
                xyz = data["xyz"]
            indices = sample(len(xyz), config["sample_seed"]+i, config["blocks"])
            samples = xyz[indices]
            world, structure = make_scene(geom, Path(tmp))
            order = MODES if i%2 == 0 else tuple(reversed(MODES))
            results, times, calls = {}, {}, {}

            def execute(mode, pts, log):
                if mode in ("fast", "repeat"):
                    return primary(world, geom, floor, pts, log)
                return baseline(world, structure, geom, floor, pts, log, mode=="reference")

            for mode in ("original", "reference", "fast"):
                execute(mode, xyz[:BATCH], [])
            dr.sync_thread()
            for mode in order:
                log = []
                start = time.perf_counter()
                vals = np.asarray(execute(mode, samples, log), dtype=float)
                dr.sync_thread()
                times[mode] = time.perf_counter()-start
                assert vals.shape == (len(indices), 2)
                results[mode] = vals
                all_results[mode].append(vals)
                elapsed[mode] += times[mode]
                total_calls[mode] += len(log)
                calls[mode] = log
            archive = dest/(name+".npz")
            np.savez_compressed(archive, indices=indices, xyz=samples, **results)
            record = dict(name=name, order=order, n=len(samples), sites=len(xyz), times=times,
                          calls=calls, sha=digest(archive),
                          check=compare(results["reference"], results["fast"]))
            save(dest/(name+".json"), record)
            files[name] = digest(dest/(name+".json"))
            print(name, {k:round(v, 3) for k,v in times.items()},record["check"],flush=True)
    values = {k: np.concatenate(v) for k,v in all_results.items()}
    comparisons = {a+"_"+b: compare(values[a], values[b]) for a,b in
                   [("original","original_repeat"), ("original","fast"),
                    ("reference","fast"), ("fast","repeat")]}
    ok = all(not (x["missing_change"] or x["path_change"] or x["above_001"] or any(x["flips"]))
             for x in (comparisons["reference_fast"], comparisons["fast_repeat"]))
    report = dict(n=len(values["fast"]), calls=total_calls, times=elapsed, checks=comparisons,
                  missing=int(np.isnan(values["fast"][:,0]).sum()), passed=ok)
    assert len(files) == 10 and report["n"] == 3200
    save(dest/"summary.json", report)
    save(dest/"manifest.json", dict(files=files, config=digest(dest/"config.json"),
                                    summary=digest(dest/"summary.json")))
    print(report,flush=True)
    if not ok:
        raise SystemExit("Mismatch with ordered control or accelerated replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    main(parser.parse_args().out.resolve())
