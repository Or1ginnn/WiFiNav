"""Read-only AP47 replay, isolated from all production workers and their caches."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager, nullcontext
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import numpy as np

from wifinav_ap_speed import compare, emit, variant

# Each three runs cover every position, then reverse the order.
ORDERS = ('ABC', 'BCA', 'CAB', 'CBA', 'BAC', 'ACB')
MODES = {'A': 'base', 'B': 'compact', 'C': 'pooled'}
TARGETS = (25, 0, 70, 12, 110, 44, 212, 0, 145, 61, 8, 96)


def select(rows, targets=TARGETS):
    """One distinct floor per case. Timing never enters the selection."""
    chosen, seen = [], set()
    for j, target in enumerate(targets):
        left = [r for r in rows if r['floor'] not in seen]
        if not left:
            break
        case = min(left, key=lambda r: (abs(r['hard'] - target), r['key'], r['sha']))
        seen.add(case['floor'])
        chosen.append(dict(case, target=target, order=ORDERS[j % len(ORDERS)]))
    return chosen


def connect(base):
    return closing(sqlite3.connect((base/'blocks.sqlite').as_uri()+'?mode=ro', uri=True))


def catalog(ap):
    rows = []
    for wave in (1, 2):
        root = ap.directory(wave)
        jobs = ap.frozen(root, ap.read(root))['jobs']
        base = root/'fine'
        pin = ap.digest(base/'pool.json')
        with connect(base) as c:
            for key, pool, receipt, sha in c.execute('select name,pool,receipt,sha from blocks'):
                m = json.loads(receipt)
                assert pool == pin and m['stage'] == 'fine'
                if m['points'] == 1024:
                    n = m['counts']
                    rows.append(dict(wave=wave, floor=jobs[key]['floor'], key=key,
                                     hard=n['hard'], extra=n['extra'], sha=sha, pool=pin))
    return select(rows)


def inputs(ap, case):
    root = ap.directory(case['wave'])
    f = ap.frozen(root, ap.read(root))
    base, key = root/'fine', case['key']
    assert ap.digest(base/'pool.json') == case['pool']
    with connect(base) as c:
        (receipt, data), = c.execute('select receipt,data from blocks where name=? and pool=? and sha=?',
                                    (key, case['pool'], case['sha'])).fetchall()
    assert sha256(data).hexdigest() == case['sha']
    with np.load(io.BytesIO(data)) as z:
        ref = dict(z)
    ids = ref.pop('ids')
    counts = ap.h.pool.validate(ref, len(ids))
    assert counts == json.loads(receipt)['counts']
    assert (len(ids), counts['hard'], counts['extra']) == (1024, case['hard'], case['extra'])
    g, fid, xyz = ap.h.trial.inputs(ap.h.BASE/'grids', f['jobs'][key], ap.h.sources()[0])
    assert np.all((ids >= 0) & (ids < len(xyz))) and np.all(ids[1:] > ids[:-1])
    return g, fid, xyz[ids], ref


def pooled(world, g, fid, xyz):
    """Pool the initial hard receivers and, separately, all flagged retries."""
    from wifinav_radio_fast import primary
    import wifinav_ray_convergence as cv
    from wifinav_ray_refine import EXTRA as refill
    log, calls = [], []
    first = np.asarray(primary(world, g, fid, xyz, log))
    ix = np.flatnonzero(~np.isfinite(first[:, 0]))
    p = np.empty((len(ix), 3))
    n = np.empty_like(p, dtype=np.int32)
    retry = np.zeros(len(ix), bool)
    if len(ix):
        schedule = tuple(group + tuple((k*1000, 20, 2) for k in extra)
                         for group, extra in zip(cv.GROUPS, cv.EXTRA))
        assert tuple(map(len, schedule)) == (9, 9) and tuple(map(len, refill)) == (8, 8)

        def gather(ids, specs):
            points = xyz[ids]
            trials = [cv.collect(world, g, fid, points, spec, calls) for spec in specs]
            if any(len(t) != len(ids) for t in trials):
                raise ValueError('short repair')
            return list(zip(*trials))

        rows = gather(ix, ((0, 32, 16),) + sum(schedule, ()))
        for i, row in enumerate(rows):
            if len(row[0]) != 1 or row[0][0][6]:
                raise ValueError('missing through component')
            p[i], n[i] = cv.evaluate(row[0], row[1:10], row[10:])
        spread, flip, seen = cv.diagnose(p, n)
        retry = (spread > 3) | flip | ~seen
        ids = np.flatnonzero(retry)
        if len(ids):
            for i, extra in zip(ids, gather(ix[ids], sum(refill, ()))):
                row = rows[i]
                p[i], n[i] = cv.evaluate(row[0], row[1:10]+extra[:8], row[10:]+extra[8:])
    clean = first[:, 0].copy()
    clean[ix] = p[:, 2]
    uncertain = np.zeros(len(xyz), bool)
    _, flip, seen = cv.diagnose(p, n)
    uncertain[ix] = flip | ~seen
    return dict(clean=clean, primary=first, hard=ix, powers=p, echoes=n, retry=retry,
                uncertain=uncertain), dict(primary_calls=len(log), repair_calls=len(calls))


def bounded(spec, mode):
    rays, depth, batch = spec
    if not rays:
        return spec
    assert mode == 'pair' and rays * depth * batch <= 240_000_000
    return rays, depth, min(16, 240_000_000 // (rays * depth))


def scratch(generate, counters):
    """Speculative capacity only. At equality replay at the full original cap."""
    def wrapper(self, *args, **kw):
        if kw['samples_per_src'] > 200_000 and kw['max_num_paths_per_src'] > 65536:
            counters['small'] += 1
            candidate = generate(self, *args, **dict(kw, max_num_paths_per_src=65536))
            if int(candidate.paths_counter[0]) < 65536:
                return candidate
            del candidate
            counters['fallback'] += 1
        return generate(self, *args, **kw)
    return wrapper


@contextmanager
def optimize(name, counters, small=False):
    import wifinav_batch2 as batches
    from sionna.rt.path_solvers import sb_deterministic as sb
    with variant('compact' if name == 'pooled' else name):
        if name != 'pooled':
            yield
            return
        # Both capacities use the same fixed per-target duplicate tables.
        assert sb.SBCandidateGenerator.MIN_SPEC_COUNT_SIZE == 16_000_000
        cls = sb.SBDeterministicCandidateGenerator
        # The original small-buffer trial frequently did both solves. Keep
        # its opt-in replay separate from the full-capacity default.
        capacity = patch.object(cls, '__call__', scratch(cls.__call__, counters)) if small else nullcontext()
        with capacity, patch.object(batches, 'tuned', bounded):
            yield


def timed(world, g, fid, xyz, name, *, small=False):
    import drjit as dr
    import wifinav_batch2 as batches
    import wifinav_radio_fast as fast
    import wifinav_ray_convergence as cv
    from wifinav_grid2 import compute, validate
    from wifinav_through import recover, tiny

    proof, traces, counters = [], {}, Counter()
    primary = fast.primary
    split = []

    def clock_primary(*args):
        data = primary(*args)
        dr.sync_thread()
        split.append(time.perf_counter())
        return data

    with optimize(name, counters, small), batches.grouping('pair'), recover(proof):
        original = cv.collect

        def traced(w, geom, floor, points, spec, log):
            rows = original(w, geom, floor, points, spec, log)
            assert len(rows) == len(points)
            # Per fan in receiver order, independent of scheduling boundaries.
            h = traces.setdefault(spec, sha256())
            for point, row in zip(points, rows):
                h.update(repr((point.tolist(), row)).encode()+b'\n')
            return rows

        solve = pooled if name == 'pooled' else compute
        with patch.object(cv, 'collect', traced), patch.object(fast, 'primary', clock_primary):
            dr.sync_thread()
            start = time.perf_counter()
            z, stats = solve(world, g, fid, xyz)
            dr.sync_thread()
            end = time.perf_counter()
    mid, = split
    assert all(tiny(i['real'], i['imag']) for i in proof)
    path = sha256(repr(sorted((k, v.hexdigest()) for k, v in traces.items())).encode()).hexdigest()
    return z, dict(name=name, seconds=end-start, primary=mid-start, repair=end-mid,
                   paths=path, rescues=len(proof), counts=validate(z, len(xyz)),
                   stats=stats, scratch=dict(counters))


def replay(ap, cases, until, *, small=False):
    ap.start()
    from audit_objectnav_ap_receiver import make_scene
    for j, case in enumerate(cases):
        remaining = until-time.time()
        if remaining < 25 + 1.5*case['hard']:
            emit(stop='budget', remaining=remaining, next_case=j)
            break
        g, fid, xyz, ref = inputs(ap, case)
        with TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            world, structure = make_scene(g, Path(tmp))
            emit(case=j, start=time.time(), **case)
            if not j:
                offset = int(ref['hard'][0])//16*16 if len(ref['hard']) else 0
                for name in MODES.values():
                    _, result = timed(world, g, fid, xyz[offset:offset+16], name, small=small)
                    emit(warmup=name, **result)
            results = {}
            for letter in case['order']:
                if time.time() >= until:
                    emit(stop='budget', case=j)
                    return
                name = MODES[letter]
                z, result = timed(world, g, fid, xyz, name, small=small)
                results[letter] = (z, result)
                emit(case=j, archive=compare(ref, z), **result)
            for letter in 'BC':
                z, result = results[letter]
                a, base = results['A']
                emit(pair=j, name=result['name'], vs_base=compare(a, z),
                     paths_equal=base['paths'] == result['paths'],
                     speed=base['seconds']/result['seconds'])
            del world, structure


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('action', choices=('plan', 'run'))
    cli.add_argument('file', type=Path)
    cli.add_argument('--sha')
    cli.add_argument('--until', type=int)
    cli.add_argument('--reproduce-small-buffer', action='store_true',
                     help='replay the original speculative allocation experiment')
    args = cli.parse_args()
    import wifinav_ap47 as ap
    if not __debug__:
        raise RuntimeError('validation requires assertions')
    ap.manifest()
    if args.action == 'plan':
        cases = catalog(ap)
        for case in cases:
            inputs(ap, case)
        with args.file.open('x') as f:
            json.dump(cases, f, sort_keys=True, indent=2)
        emit(plan=ap.digest(args.file), cases=len(cases), hard=[r['hard'] for r in cases],
             extra=[r['extra'] for r in cases])
    else:
        assert time.time() < args.until <= time.time()+1200
        cases = json.loads(ap.checked(args.file, args.sha).read_text())
        emit(plan=args.sha, device=os.environ['CUDA_VISIBLE_DEVICES'], small=args.reproduce_small_buffer,
             driver=ap.digest(Path(__file__)), until=args.until)
        replay(ap, cases, args.until, small=args.reproduce_small_buffer)


if __name__ == '__main__':
    main()
