"""Offline matched-budget ray union for the frozen Train repair sample."""
import argparse
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from objectnav_receiver_v2 import VERTEX_TOLERANCE_M
from wifinav_radio_fast import columns, initialize, Saturated
from wifinav_radio_stress import BASE, PIN, PARENT, ROOT, checked, commit, digest, load, save
from wifinav_val_complete import transmitted

SOURCE = PARENT/"confirm01"
HASH = "c4e131873b7a148a5c3db1b261b09afebf0ceb7be456faece8969b0b5a992e24"
# Two disjoint sets, each with 7 million launch directions. Final pair withheld
# from the respective smaller search. Direct ray is traced separately, once.
GROUPS = (((1_000_000, 12, 8), (2_000_000, 16, 4), (4_000_000, 20, 1)),
          ((1_500_000, 16, 4), (2_500_000, 20, 2), (3_000_000, 20, 2)))
CAP = 1_200_000


def distinct(rays):
    """Canonicalize (interactions, vertices, delay, gain, theta, phi, specular).

    No diffuse paths. For a given transmitter/receiver there is at most one
    straight component. Ignore padding and retain only one copy of each echo.
    """
    unique = []
    for r in sorted(rays, key=lambda a: (a[2], a[0], a[1], a[4], a[5], a[3].real, a[3].imag)):
        if not any((not r[6] and not v[6]) or
                   (r[0] == v[0] and all(math.dist(p, q) <= VERTEX_TOLERANCE_M
                                        for p, q in zip(r[1], v[1]))) for v in unique):
            unique.append(r)
    return unique


def power(rays):
    """Clean power of the common 4 x 64 channel, without packet timing offset."""
    if not rays:
        return np.nan
    from audit_objectnav_ap_receiver import FREQUENCIES, TX_DBM, WAVELENGTH
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]]) * WAVELENGTH / 4
    delays = np.array([r[2] for r in rays], dtype=float)
    gains = np.array([r[3] for r in rays])
    t, p = np.array([(r[4], r[5]) for r in rays]).T
    directions = np.column_stack((np.sin(t)*np.cos(p), np.sin(t)*np.sin(p)))
    array = np.exp(2j*np.pi/WAVELENGTH * (sides @ directions.T))
    taps = gains[:,None] * np.exp(-2j*np.pi*delays[:,None]*FREQUENCIES)
    energy = float(np.mean(np.abs(array @ taps)**2))
    if not math.isfinite(energy) or energy <= 0:
        raise ValueError("Invalid nonempty channel")
    return TX_DBM + 10*math.log10(energy)


def extract(paths, count):
    from sionna.rt.constants import InteractionType
    valid = np.asarray(paths.valid)[:,0,:]
    assert len(valid) == count
    if not valid.size:
        return [[] for _ in range(count)]
    ids = columns(np.asarray(paths._rx_ind), np.asarray(paths._path_ind), valid.shape)
    re, im = paths.a
    gains = np.asarray(re)[:,0,0,0,:] + 1j*np.asarray(im)[:,0,0,0,:]
    delays, theta, phi = [np.asarray(x)[:,0,:] for x in (paths.tau, paths.theta_r, paths.phi_r)]
    types = np.asarray(paths.interactions)[:,:,0,:]
    vertices = np.asarray(paths.vertices)[:,:,0,:,:]
    result = []
    for i, cols in enumerate(ids):
        assert valid[i,cols].all() and len(cols)==valid[i].sum()
        row = []
        for j in cols:
            seq = types[:,i,j]
            mask = seq != 0
            row.append((tuple(seq[mask].tolist()), tuple(map(tuple, vertices[mask,i,j,:].tolist())),
                        float(delays[i,j]), complex(gains[i,j]), float(theta[i,j]), float(phi[i,j]),
                        bool(np.any(seq & InteractionType.SPECULAR))))
        result.append(row)
    return result


def collect(world, geom, floor, xyz, spec, log):
    from sionna.rt import Receiver, Transmitter, PathSolver
    from audit_objectnav_ap_receiver import TX_DBM
    from run_objectnav_ap_radio import habitat_to_glb
    cfg = geom["config"]
    ap, = geom["floors"][floor]["candidates"]
    tx = habitat_to_glb([ap["xyz"]], cfg["ap_height_above_floor_m"])[0]
    rx = habitat_to_glb(xyz, cfg["rx_height_above_floor_m"])
    rays, depth, group = spec

    def batch(points):
        solver = PathSolver(deterministic=True)
        if not rays:
            solver._candidate_generator = transmitted
        validate = solver._image_method

        def guard(*args, **kwargs):
            size = int(kwargs["paths"].buffer_size)
            log.append([rays, len(points), size])
            if size >= CAP:
                raise Saturated
            return validate(*args, **kwargs)

        solver._image_method = guard
        assert not world.transmitters and not world.receivers
        names = []
        try:
            world.add(Transmitter(name="tx", position=tx.tolist(), power_dbm=TX_DBM))
            names.append("tx")
            for i, point in enumerate(points):
                name = f"rx-{i}"
                world.add(Receiver(name=name, position=point.tolist()))
                names.append(name)
            paths = solver(world, max_depth=depth, max_num_paths_per_src=CAP,
                           samples_per_src=rays or 50_000, los=True, specular_reflection=True,
                           refraction=True, diffuse_reflection=False, seed=86)
            return extract(paths, len(points))
        except Saturated:
            if len(points)==1:
                raise
        finally:
            for name in reversed(names):
                world.remove(name)
        return [v for part in np.array_split(points, 2) for v in batch(part)]

    return [v for j in range(0,len(rx),group) for v in batch(rx[j:j+group])]


def compare(straight, *runs):
    assert len(straight)==1 and not straight[0][6] and len(runs)==6
    raw = [distinct(r) for r in runs]
    a, b = sum(runs[:3], []), sum(runs[3:], [])
    pooled = [distinct(x) for x in (a,b,a+b)]
    combined = [straight + [r for r in group if r[6]] for group in pooled]
    sets = raw + pooled + combined + [straight]
    return ([power(x) for x in sets], [len(x) for x in sets],
            [sum(not r[6] for r in x) for x in raw], len(straight[0][0]))


def stats(data):
    out = {}
    for label, i, j in [("single",2,5), ("union",6,7), ("anchored",9,10)]:
        a,b = data[:,i],data[:,j]
        both = np.isfinite(a+b)
        delta = abs(a[both]-b[both])
        out[label] = dict(pairs=len(delta), median=float(np.median(delta)) if len(delta) else None,
            within3=int(sum(delta<=3)), within5=int(sum(delta<=5)),
            flips=int(sum((a[both]<-75)!=(b[both]<-75))))
    return out


def main(out):
    if not __debug__ or ROOT/"runtime/diagnostics" not in out.parents:
        raise ValueError("Use fresh diagnostic directory with assertions enabled")
    import mitsuba as mi
    mi.set_variant("cuda_ad_mono_polarized")
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    assert mi.variant()=="cuda_ad_mono_polarized"
    prior = load(checked(SOURCE/"manifest.json", HASH))
    layout = load(checked(BASE/"manifest.json", PIN))
    out.mkdir()
    save(out/"config.json",dict(commit=commit(), source=HASH, layout=PIN, groups=GROUPS,
         through=[0,32,16], cap=CAP, gpu=os.environ["CUDA_VISIBLE_DEVICES"], seed=86,
         tolerance=VERTEX_TOLERANCE_M, script=digest(Path(__file__))))
    files, results = {}, []
    with TemporaryDirectory(dir=out) as tmp:
        for key, sha in prior["files"].items():
            meta = load(checked(SOURCE/(key+".json"),sha))
            with np.load(checked(SOURCE/(key+".npz"),meta["sha"])) as d:
                ix = d["reviewed_indices"]
                ids, xyz, old = d["indices"][ix], d["xyz"][ix], d["final"][ix]
                conflict = ~d["supported"][:,1]
            scene, floor, _ = key.split(".")
            info = load(checked(BASE/key/"result.json", layout["files"][key]))
            name = "channel/"+scene+".geometry.json"
            g = load(checked(BASE/key/name, info["files"][name]))
            log = []
            powers = np.empty((len(ids),13))
            counts = np.empty_like(powers,dtype=int)
            through = np.empty((len(ids),6),int)
            hits = np.empty(len(ids),int)
            if len(ids):
                world, _ = make_scene(g,Path(tmp))
                trials = [collect(world,g,floor,xyz,spec,log)
                          for spec in ((0,32,16),)+GROUPS[0]+GROUPS[1]]
                assert all(len(t)==len(ids) for t in trials)
                for i, row in enumerate(zip(*trials)):
                    powers[i], counts[i], through[i], hits[i] = compare(*row)
            results.append(powers)
            arc = out/(key+".npz")
            with arc.open("xb") as f:
                np.savez_compressed(f, indices=ids, xyz=xyz, old=old, conflict=conflict,
                    powers=powers, counts=counts, through=through, hits=hits)
            save(out/(key+".json"), dict(sha=digest(arc), calls=log, stats=stats(powers)))
            files[key] = digest(out/(key+".json"))
            print(key,len(ids),stats(powers),flush=True)
    data = np.concatenate(results)
    assert len(files)==10 and len(data)==117 and np.isfinite(data[:,9:]).all()
    save(out/"summary.json",stats(data))
    save(out/"manifest.json",dict(files=files, config=digest(out/"config.json"),
                                   summary=digest(out/"summary.json")))
    print(stats(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    main(parser.parse_args().destination.resolve())
