"""Record primary path histories. Verify archived runs or trace extra independent seeds."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def capture(trace, q, input_path, reference, dest, seed):
    # Keep the production tap selection untouched. Associate each output with
    # its input vertices by the exact five coefficients of that path.
    base = trace.taps
    rows = []

    def record(raw):
        keep = base(raw)
        pool = {}
        for types, xyz, tau, gain, theta, phi, _ in raw:
            pool.setdefault((gain.real, gain.imag, tau, theta, phi), []).append((types, xyz))
        links = []
        for tap in keep:
            choices = pool[tap]
            if any(c != choices[0] for c in choices):
                raise ValueError('ambiguous path history')
            links.append(choices.pop())
        rows.append(links)
        return keep

    dest.mkdir(exist_ok=True, parents=True)
    key = input_path.name
    with TemporaryDirectory(dir=dest) as scratch:
        args = argparse.Namespace(q=q, out=Path(scratch), seed=seed, rays=200000, rotate=False,
                                  repair=None, batch=16)
        trace.taps = record
        try:
            trace.trace(args, input_path)
        finally:
            trace.taps = base
        with np.load(args.out/key) as run:
            offsets = run['offsets']
            primary = run['taps']
            if not np.array_equal(np.diff(offsets), [len(r) for r in rows]):
                raise ValueError('tap order mismatch')
        if reference is not None:
            with np.load(reference/key) as frozen, np.load(args.out/key) as run:
                for k in ('source', 'quality', 'rays', 'seed', 'rotate', 'batch', 'batches', 'faces',
                          'carrier', 'offsets', 'taps', 'through'):
                    # The original seed-86 primary file predates three metadata fields.
                    if seed == 86 and k in ('rotate', 'through', 'batch') and k not in frozen:
                        continue
                    if not np.array_equal(run[k], frozen[k]):
                        raise ValueError('archive mismatch: '+k)
    types, vertices = zip(*(pair for row in rows for pair in row))
    depth = np.array(list(map(len, types)), dtype=np.int32)
    if not np.array_equal(depth, list(map(len, vertices))):
        raise ValueError('interaction size mismatch')
    np.savez_compressed(dest/key, types=np.array([k for row in types for k in row], np.int8),
                        vertices=np.array([p for row in vertices for p in row], np.float32),
                        offsets=offsets, ptr=np.r_[0, np.cumsum(depth)],
                        primary=primary, archive=digest(reference/key) if reference else '', source=digest(input_path), seed=seed)
    print('matched', key, len(rows), len(depth), flush=True)


if __name__ == '__main__':
    import mitsuba as mi
    mi.set_variant(os.environ['WIFINAV_RAY_VARIANT'])
    from wifinav_radio_fast import initialize
    import wifinav_joint_trace as trace
    initialize()
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ['q', 'joint', 'stage', 'out']:
        ap.add_argument(key, type=Path)
    ap.add_argument('--part', type=int, choices=range(3), required=True)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--extra', action='store_true')
    mode.add_argument('--fresh', action='store_true',
                      help='Twelve additional seeds for disjoint repeatability tests')
    mode.add_argument('--confirm', action='store_true',
                      help='Reserve eight different seeds for a final paired replication')
    args = ap.parse_args()
    if digest(Path(trace.__file__)) != '4431bb12f8a9823cc42e2305d5f06a0b1088ff6129670015bc3e0ed84251ba54':
        raise ValueError('unexpected frozen solver')
    groups = ([(288, None), (389, None)] if args.extra else
              [(86, args.joint/'trace'), (187, args.stage/'seed')])
    if args.fresh or args.confirm:
        indices = range(16, 24) if args.confirm else range(4, 16)
        groups = [(86 + 101 * i, None) for i in indices]
        if any((args.out/str(s)/f.name).exists() for s, _ in groups
               for f in sorted((args.joint/'inputs').glob('*.npz'))[args.part::3]):
            raise FileExistsError('fresh capture requires unused per-part outputs')
    for seed, ref in groups:
        for f in sorted((args.joint/'inputs').glob('*.npz'))[args.part::3]:
            capture(trace, args.q, f, ref, args.out/str(seed), seed)
