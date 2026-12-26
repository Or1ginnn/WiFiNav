"""Reprice the full screened 2 cm sweep by original cell crossings and AP IDs."""
from collections import Counter
from functools import lru_cache
import json

import numpy as np

from wifinav_physical_graph import digest
from wifinav_physical_summary import validate
from wifinav_potential import simple
from wifinav_recovery import score
from wifinav_spatial import pieces
from wifinav_trade import TIE, price, offset
from wifinav_wide_routes import checked_floor, code, navigation, parse, publish


def readings(gains, idx, layout):
    """Reconstruct service runs directly from the named channels, no native slots."""
    a, p, b, q = layout
    if b == -1:
        return gains[a, idx] + p, 0
    db = np.vstack((gains[a, idx] + p, gains[b, idx] + q))
    slot = int(db[1, 0] > db[0, 0])
    # Outside the hysteresis band the stronger radio becomes the serving AP.
    # Inside the band the most recent such decision stays in effect.
    diff = db[1] - db[0]
    decisions = np.flatnonzero(np.abs(diff) >= 3.)
    changes = (diff[decisions] > 0).astype(int)
    service = np.r_[slot, changes][np.searchsorted(decisions, np.arange(len(idx)), side='right')]
    return db[service, np.arange(len(idx))], int(np.count_nonzero(np.diff(service)))


def reprice(parts, layout, gains, valid, expected):
    x, idx, ds = parts
    values, hops = readings(gains, idx, layout)
    replay = score((x, np.arange(len(ds)), ds), values, np.zeros(len(ds), bool))
    replay.update(cost=price(zip(values, ds)), mean_dbm=float(np.average(values, weights=ds)),
                  masked=float(ds[~valid[idx]].sum()), hops=hops)
    return max(abs(replay[k] - expected[k]) for k in (
        'peak', 'length', 'exposed', 'cost', 'mean_dbm', 'masked', 'hops'))


def edge_ids(edges):
    return np.sort((edges[:,0].astype(np.int64) << 32) + edges[:,1])


def reverse_check(record, data, tree, check, gains, valid, menu):
    p, edges, tasks = data
    if set(record['tasks']) != set(tasks):
        raise ValueError('task set mismatch')
    shared = edge_ids(edges)
    expected = {code(row): row for row in menu}
    seen = Counter()
    largest = 0.
    for tid, t in record['tasks'].items():
        u, extra, base = tasks[tid]
        pts = np.vstack([p,u])
        private = edge_ids(extra)
        if base.tolist() != t['base_ids'] or set(t['layouts']) != set(expected):
            raise ValueError('changed shortest path or layout set')

        @lru_cache(None)
        def chord(a,b):
            ids = shared if b < len(p) else private
            key = (a << 32) + b
            j = np.searchsorted(ids, key)
            return j < len(ids) and ids[j] == key and check(a,b,pts)

        @lru_cache(None)
        def walk(which):
            if not -1 <= which < len(t['paths']):
                raise ValueError('bad alternative id')
            path = base if which == -1 else np.asarray(t['paths'][which])
            if (path[0] != base[0] or path[-1] != base[-1] or
                    any(not chord(int(min(a,b)), int(max(a,b))) for a,b in zip(path,path[1:]))):
                raise ValueError('illegal navigation edge')
            xyz = pts[path]
            gap = offset(pts[base,::2], xyz[:,::2])[1] if which >= 0 else 0.
            seen['paths'] += 1
            return pieces(xyz,tree), gap, which < 0 or simple(xyz[:,::2])

        baseline, _, _ = walk(-1)
        for name, r in t['layouts'].items():
            layout = expected[name]
            count, _ = validate(r)
            seen[r['state']] += 1
            seen['strict'] += count['strict']
            largest = max(largest, reprice(baseline, layout, gains, valid, r['base']))
            if 'alt' in r:
                if r['path'] < 0 or r['state'] not in ('change', 'loop'):
                    raise ValueError('invalid candidate')
                parts, gap, ok = walk(r['path'])
                if (r['state'] == 'change') != ok:
                    raise ValueError('simple-path classification mismatch')
                largest = max(largest, abs(gap-r['gap']), reprice(parts,layout,gains,valid,r['alt']))
            elif r['path'] != -1 or r['gap'] != 0:
                raise ValueError('unexpected alternative')
            if largest > TIE:
                raise ValueError((tid, name, largest))
        if walk.cache_info().currsize != len(t['paths'])+1:
            raise ValueError('unreferenced candidate')
    return seen, largest


def verify(args):
    key = args.floor
    header, inp, tree, data, gains, valid, menu = checked_floor(args)
    check = navigation(key, inp, data[0])
    path = args.out/'solved'/(key+'.json')
    result = json.loads(path.read_text())
    if any(result[k] != v for k,v in header.items()):
        raise ValueError('different field, graph, solver or menu')
    counts, err = reverse_check(result, data, tree, check, gains, valid, menu)
    out = dict(counts=counts, max_error=err, solved_sha=digest(path))
    publish(args.out/'checks'/(key+'.json'), out)
    print(key, out, flush=True)


if __name__ == '__main__':
    verify(parse(__doc__))
