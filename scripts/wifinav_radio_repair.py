"""Recover unresolved offline RSSI points, retaining provenance and the primary field."""
import argparse
from pathlib import Path
import os
from tempfile import TemporaryDirectory

import numpy as np

from wifinav_radio_fast import CASE, initialize, primary
from wifinav_radio_speed import BASE, PIN, ordered, sample
from wifinav_v2_train import ROOT, commit, digest, load, save
from wifinav_val_complete import checked, transmitted

SOURCE = ROOT / "runtime/diagnostics/wifinav_radio_speed_20261215/run01"
SOURCE_SHA = "85b865efa563eaf3103ed9f3f313a8deaaad80581a8ee378575862e50c92e1a6"
# Priority order is fixed before inspecting any retry results. Changing sample
# count changes the actual ray directions, so the searches are not nested.
# (name, samples, interaction limit, receivers per group, candidate capacity)
RETRIES = (
    ("dense", 1_000_000, 12, 8, 1_200_000),
    ("deep", 2_000_000, 16, 4, 1_200_000),
    ("legacy", 50_000, 6, 16, 400_000),
    ("alt225", 225_000, 12, 16, 400_000),
    ("alt250", 250_000, 12, 16, 400_000),
    ("alt500", 500_000, 12, 8, 800_000),
    ("through_only", 0, 32, 16, 400_000),
)
LABELS = ("unresolved", "primary") + tuple(x[0] for x in RETRIES)
THROUGH = LABELS.index("through_only")


def validate(values, n):
    a = np.asarray(values, dtype=float)
    if a.shape != (n, 2) or np.isinf(a).any():
        raise ValueError("Expected one power and ray count per site")
    counts = a[:, 1]
    if not np.isfinite(counts).all() or (counts < 0).any() or (counts != np.floor(counts)).any():
        raise ValueError("Invalid ray count")
    if ((counts == 0) & np.isfinite(a[:, 0])).any():
        raise ValueError("Power without a ray")
    return a


def repair(first, trace):
    """trace(stage, ids) returns (power, path count) in requested order."""
    first = validate(first, len(first))
    values = first.copy()
    method = np.isfinite(values[:, 0]).astype(np.uint8)
    history = []
    for stage, spec in enumerate(RETRIES, 2):
        ids = np.flatnonzero(method == 0)
        if not len(ids):
            break
        attempt = validate(trace(spec, ids), len(ids))
        hit = np.isfinite(attempt[:, 0])
        if stage == THROUGH and np.any(attempt[hit, 1] != 1):
            raise ValueError("Expected a single through component")
        values[ids[hit]] = attempt[hit]
        method[ids[hit]] = stage
        history.append(dict(stage=stage, requested=ids.tolist(), found=ids[hit].tolist(),
                            paths=attempt[:, 1].astype(int).tolist()))
    known = np.isfinite(first[:, 0])
    if not np.array_equal(values[known], first[known]):
        raise ValueError("Primary field was changed")
    return values, method, history


def retry(world, structure, geom, floor, points, spec, log):
    """Bound GPU memory separately for each pass. Never accept a saturated solve."""
    from audit_objectnav_ap_receiver import WAVELENGTH, simulate
    from sionna.rt import PathSolver
    name, rays, depth, group_size, cap = spec
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]]) * WAVELENGTH / 4

    class StableSolver(PathSolver):
        def __call__(self, *args, **kwargs):
            return ordered(super().__call__(*args, **kwargs))

    def batch(pts):
        solver = StableSolver(deterministic=True)
        if name == "through_only":
            solver._candidate_generator = transmitted
        tally = []
        _, _, obs = simulate(world, structure, geom, dict(floor=floor, case=CASE), pts,
            np.broadcast_to(sides, (len(pts), 4, 2)), max_interactions=depth,
            deterministic=True, consolidate_rays=True, ray_samples=rays or 50_000,
            path_limit=cap, candidate_counts=tally, solver=solver)
        count, = tally
        log.append([name, len(pts), count])
        if count >= cap:
            if len(pts) == 1:
                raise RuntimeError("Singleton saturated, refusing to label it")
            return [p for piece in np.array_split(pts, 2) for p in batch(piece)]
        return [(v["clean_dbm"], v["paths"]) for v in obs]

    return [p for j in range(0, len(points), group_size)
            for p in batch(points[j:j+group_size])]


def complete(world, structure, geom, floor, xyz):
    """Single-floor production interface. Consumers must preserve method=0 and THROUGH."""
    primary_log, retry_log = [], []
    first = np.array(primary(world, geom, floor, xyz, primary_log), dtype=float)

    def trace(spec, ids):
        return retry(world, structure, geom, floor, xyz[ids], spec, retry_log)

    values, method, history = repair(first, trace)
    return dict(primary=first, clean=values[:, 0], paths=values[:, 1].astype(int),
                method=method), dict(initial=primary_log, retries=retry_log, history=history)


def summarize(first, clean, method, crossings):
    if not np.array_equal(method == 0, np.isnan(clean)) or not np.array_equal(
            method == 1, np.isfinite(first[:, 0])):
        raise ValueError("Invalid provenance")
    missing = method != 1
    solved = (method > 1) & (method != THROUGH)
    return dict(n=len(clean), sources=dict(zip(LABELS, np.bincount(
        method, minlength=len(LABELS)).tolist())),
        no_primary=int(missing.sum()), blocked=int((missing & (crossings > 0)).sum()),
        multiple_groups=int((missing & (crossings > 1)).sum()),
        radio_ge={str(g):int(np.sum(solved & (clean >= g))) for g in [-84, -75, -67]},
        through_ge={str(g):int(np.sum((method == THROUGH) & (clean >= g))) for g in [-84,-75,-67]})


def main(dest):
    if not __debug__ or ROOT/"runtime/diagnostics" not in dest.parents:
        raise ValueError("Use a fresh runtime/diagnostics output directory with checks on")
    import mitsuba as mi
    mi.set_variant("cuda_ad_mono_polarized")
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    if mi.variant() != "cuda_ad_mono_polarized":
        raise RuntimeError("Not running on the selected GPU")
    speed = load(checked(SOURCE/"manifest.json", SOURCE_SHA))
    prev = load(checked(SOURCE/"config.json", speed["config"]))
    origin = load(checked(BASE/"manifest.json", PIN))
    checked(Path(__file__).with_name("wifinav_radio_fast.py"), prev["fast_sha"])
    checked(Path(__file__).with_name("wifinav_radio_speed.py"), prev["script_sha"])
    assert prev["source"] == PIN and load(checked(SOURCE/"summary.json", speed["summary"]))["passed"]
    dest.mkdir()
    save(dest/"config.json", dict(commit=commit(), gpu=os.environ["CUDA_VISIBLE_DEVICES"],
        script=digest(Path(__file__)), input=SOURCE_SHA, layout=PIN, seed=86,
        stages=RETRIES, labels=LABELS, primary=prev["fast_sha"]))
    files, all_data = {}, []
    with TemporaryDirectory(dir=dest) as tmp:
        for idx, f in enumerate(load(checked(BASE/"summary.json", origin["summary"]))["floors"]):
            stem = f["stem"]
            scene, floor = stem.split(".")
            key = stem + ".%02d" % (1 + f["selected"])
            old = load(checked(SOURCE/(key+".json"), speed["files"][key]))
            with np.load(checked(SOURCE/(key+".npz"), old["sha"])) as src:
                xyz, ids, control = src["xyz"], src["indices"], src["fast"]
                assert np.array_equal(control, src["reference"], equal_nan=True)
            folder = BASE/key
            meta = load(checked(folder/"result.json", origin["files"][key]))

            def source(file):
                return checked(folder/file, meta["files"][file])

            geom = load(source("channel/"+scene+".geometry.json"))
            with np.load(source("channel/"+stem+".npz")) as z:
                assert np.array_equal(ids, sample(len(z["xyz"]), prev["sample_seed"]+idx))
                assert np.array_equal(xyz, z["xyz"][ids])
                former = z["method"][ids]
            world, structure = make_scene(geom, Path(tmp))
            ap, = geom["floors"][floor]["candidates"]
            _, walls = structure.links(ap["xyz"], xyz)
            crossings = np.array(list(map(len, walls)))
            result, logs = complete(world, structure, geom, floor, xyz)
            if not np.array_equal(result["primary"], control, equal_nan=True):
                raise RuntimeError(f"Primary drift in {key}")
            arrays = [result["primary"], result["clean"], result["method"], crossings]
            all_data.append(arrays)
            stats = summarize(*arrays)
            arc = dest/(key+".npz")
            with arc.open("xb") as stream:
                np.savez_compressed(stream, indices=ids, xyz=xyz, crossings=crossings,
                                    old_layout_method=former, **result)
            save(dest/(key+".json"), dict(sha=digest(arc), stats=stats, **logs))
            files[key] = digest(dest/(key+".json"))
            print(key, stats["sources"], flush=True)
    report = summarize(*(np.concatenate(a) for a in zip(*all_data)))
    assert len(files) == 10 and report["n"] == 3200 and report["no_primary"] == 117
    save(dest/"summary.json", report)
    save(dest/"manifest.json", dict(files=files, config=digest(dest/"config.json"),
                                    summary=digest(dest/"summary.json")))
    print(report, flush=True)
    if report["sources"]["unresolved"]:
        raise SystemExit("Retained unresolved points. Do not publish as a complete field.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    main(cli.parse_args().destination.resolve())
