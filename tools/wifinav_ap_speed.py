"""Isolated A/B timing for the one-source deterministic Sionna path solver.

The general multi-source handling is redundant for our one-AP scenes. Keep
Sionna's counting and replay loops intact, compact usable lanes in traversal
order and assign one contiguous range after the direct paths. No GPU worker
or library installation is modified by this benchmark.
"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

BASE_COMMIT = '96bdaabc616b735e20d8140484020d1796d3c559'
CASES = [('y9hTuugGdiq.L3', 1024), ('bCPU9suPUw9.L3', 1024), ('MHPLjHsuG27.L1', 6144)]
MAX_UINT = 2**32-1


def single_source(self, mi_scene, src_positions, tgt_positions, paths, samples_per_src,
                  max_num_paths_per_src, max_depth, paths_counter_per_source,
                  specular_reflection, diffuse_reflection, refraction, diffraction,
                  edge_diffraction, seed, src_boxes=None):
    import drjit as dr
    import mitsuba as mi
    from sionna.rt.path_solvers import sb_deterministic as sb

    if dr.width(src_positions) != 1 or diffuse_reflection or diffraction or edge_diffraction:
        raise ValueError('one source and specular transmission/reflection only')
    n = samples_per_src
    receivers = dr.width(tgt_positions)
    size = n * receivers * max_depth
    if not 0 < size < MAX_UINT:
        raise ValueError('unsupported lane count')
    args = (mi_scene, src_positions, tgt_positions, n, max_num_paths_per_src, max_depth,
            paths, paths_counter_per_source, specular_reflection, diffuse_reflection,
            refraction, diffraction, edge_diffraction, self._sampler)
    with dr.scoped_set_flag(dr.JitFlag.OptimizeLoops, False):
        self._sampler.seed(seed, n)
        hashes, winners = self._shoot_and_bounce_loop(*args, counting_mode=True, src_boxes=src_boxes)
    assert dr.width(hashes) == size and paths.buffer_size < 2**31
    # A single source has the same lane order before and after regrouping.
    # Filtering by the two original winner tables must precede the capacity cut.
    mask = hashes != sb.NO_PATH_RECORDED_MARKER
    regular = mask & (hashes != sb.NON_SPECULAR_PATH_MARKER)
    h0, h1 = sb.extract_hashes_from_u64(hashes)
    ray = (dr.arange(mi.UInt32, size) // receivers) % n
    win0 = dr.gather(mi.UInt32, winners[0], h0, active=regular) == ray
    win1 = dr.gather(mi.UInt32, winners[1], h1, active=regular) == ray
    indices = dr.compress((hashes == sb.NON_SPECULAR_PATH_MARKER) | (regular & win0 & win1))
    total = dr.width(indices)
    if not total:
        return
    prev = int(paths.paths_counter[0])
    if int(paths_counter_per_source[0]) != prev:
        raise ValueError('unexpected direct-path count')
    added = min(total, max_num_paths_per_src-prev, paths.buffer_size-prev)
    if added <= 0:
        return
    ordinal = dr.arange(mi.UInt32, added)
    if added != total:
        indices = dr.gather(mi.UInt32, indices, ordinal)
    non_specular = dr.gather(mi.UInt64, hashes, indices) == sb.NON_SPECULAR_PATH_MARKER
    offsets = dr.full(mi.UInt32, MAX_UINT, size)
    dr.scatter(offsets, (ordinal + prev) | (mi.UInt32(non_specular) << 31), indices)
    present = dr.zeros(mi.UInt32, n)
    dr.scatter_reduce(dr.ReduceOp.Max, present, mi.UInt32(1), (indices // receivers) % n)
    dr.scatter_add(paths_counter_per_source, mi.UInt32(added), mi.UInt32(0))
    with dr.scoped_set_flag(dr.JitFlag.OptimizeLoops, False):
        self._sampler.seed(seed, n)
        self._shoot_and_bounce_loop(*args, output_offset=offsets,
                                   thread_has_output=(present != 0), src_boxes=src_boxes)
    paths.advance_paths_counter(dr.opaque(mi.UInt32, added))


@contextmanager
def variant(name):
    from sionna.rt.path_solvers import sb_deterministic as sb
    cls = sb.SBDeterministicCandidateGenerator
    original = cls._shoot_and_bounce
    try:
        if name == 'compact':
            cls._shoot_and_bounce = single_source
        elif name != 'base':
            raise ValueError(name)
        yield
    finally:
        cls._shoot_and_bounce = original


def compare(ref, new):
    if ref.keys() != new.keys():
        raise ValueError('array keys')
    diff = {}
    for key, a in ref.items():
        b = new[key]
        if a.dtype != b.dtype or a.shape != b.shape:
            diff[key] = 'shape/dtype'
        else:
            count = int(np.count_nonzero((a != b) & ~(np.isnan(a) & np.isnan(b))))
            if count:
                diff[key] = count
    a, b = ref['clean'], new['clean']
    return dict(diff=diff, max_db=float(abs(a-b).max()),
                flips={str(t): int(((a < t) != (b < t)).sum()) for t in [-75, -67]})


def archived(key, start):
    from wifinav_grid2 import load, checked, block_path
    from wifinav_position import BASE, ROOT, sources
    grid, records = sources()
    info = grid[key]
    g = load(checked(ROOT/info['geometry'], info['sha']))
    prefix = str(block_path(BASE, key, start))
    meta = Path(prefix+'.json')
    rec = load(checked(meta, records[key]['blocks'][meta.name]))
    assert (rec['key'], rec['start'], rec['n'], rec['batch_mode']) == (key, start, 1024, 'pair')
    with np.load(checked(Path(prefix+'.npz'), rec['sha'])) as raw:
        ref = dict(raw)
    xyz = np.load(checked(BASE/'grids'/(key+'.npy'), info['grid']))
    return g, xyz[start:start+1024], ref, rec


def submit(world, g, fid, xyz, name):
    import drjit as dr
    from wifinav_batch2 import grouping
    from wifinav_grid2 import compute, validate
    from wifinav_through import recover, tiny
    proof = []
    dr.sync_thread()
    begin = perf_counter()
    with variant(name), grouping('pair'), recover(proof):
        z, stats = compute(world, g, fid, xyz)
    dr.sync_thread()
    duration = perf_counter()-begin
    result = validate(z, len(xyz))
    assert all(tiny(i['real'], i['imag']) for i in proof)
    return z, dict(name=name, seconds=duration, stats=stats, counts=result)


def emit(**record):
    print(json.dumps(record, allow_nan=False), flush=True)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--backend', choices=['cpu', 'gpu'], required=True)
    cli.add_argument('--cases', nargs='+', type=int, choices=range(len(CASES)), default=[0, 1, 2])
    cli.add_argument('--points', type=int, choices=[16, 32, 64, 128, 256, 512, 1024], default=1024)
    cli.add_argument('--rounds', type=int, choices=[1, 2, 3], default=2)
    cli.add_argument('--offset', type=int, default=0)
    opt = cli.parse_args()
    device = os.environ['CUDA_VISIBLE_DEVICES']
    cpu = opt.backend == 'cpu'
    if not __debug__ or cpu != (not device) or ',' in device:
        raise ValueError('choose CPU or a single reserved GPU')
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized' if cpu else 'cuda_ad_mono_polarized')
    import drjit as dr
    from wifinav_grid2 import commit
    from wifinav_radio_fast import initialize
    from wifinav_wide import subset
    from audit_objectnav_ap_receiver import make_scene
    assert commit() == BASE_COMMIT
    initialize()
    assert mi.variant() == ('llvm_ad_mono_polarized' if cpu else 'cuda_ad_mono_polarized')
    if cpu:
        dr.set_thread_count(8)
    emit(version=BASE_COMMIT, driver=sha256(Path(__file__).read_bytes()).hexdigest()
         if Path(__file__).is_file() else 'stdin', device=device, options=vars(opt))
    for idx in opt.cases:
        k, start = CASES[idx]
        g, xyz, ref, meta = archived(k, start)
        assert 0 <= opt.offset <= 1024-opt.points and opt.offset % 16 == 0
        xyz = xyz[opt.offset:opt.offset+opt.points]
        stored = subset(ref, opt.offset, opt.points)
        fid = k.split('.')[1]
        with TemporaryDirectory() as tmp:
            world, structure = make_scene(g, Path(tmp))
            emit(case=idx, floor=k, start=start+opt.offset, source=meta['sha'],
                 n=len(xyz), difficult=len(stored['hard']))
            for name in ('base', 'compact'):
                _, log = submit(world, g, fid, xyz[:16], name)
                emit(warmup=idx, **log)
            for rep in range(opt.rounds):
                pair = {}
                order = ('base', 'compact') if (idx+rep)%2 == 0 else ('compact', 'base')
                for name in order:
                    z, log = submit(world, g, fid, xyz, name)
                    pair[name] = (z, log)
                    emit(case=idx, rep=rep, archive=compare(stored, z), **log)
                check = compare(pair['base'][0], pair['compact'][0])
                emit(case=idx, rep=rep, comparison=check,
                     speed=pair['base'][1]['seconds']/pair['compact'][1]['seconds'])
                if check['diff'] or pair['base'][1]['stats'] != pair['compact'][1]['stats']:
                    raise ValueError('inconsistent solver outputs')
            del world, structure
    emit(done=True)


if __name__ == '__main__':
    main()
