"""Re-solve a screened menu of single and dual APs on the fixed 2 cm graph.

Inputs are quality and graph caches from the 944-task experiment plus a
fine/<floor>.npz containing the complete menu and the gains it references.
The navigation topology and metric are independent of the candidate list.
"""
import argparse
from functools import lru_cache
import json
import os
from pathlib import Path
import time

import numpy as np
from scipy.spatial import cKDTree

from wifinav_physical_cuts import cuts
from wifinav_physical_graph import digest, load_floor
from wifinav_physical_routes import EPS, MANIFEST, SWEEP, Graph, library, metric, strict
from wifinav_physical_summary import read, validate
from wifinav_potential import simple
from wifinav_spatial import pieces
from wifinav_trade import TIE, offset

MASK = 'f19ae4f96e0b6a0c708be34e1f3e835051f78f42e6a715ed409459cdbcf8d48b'
POWERS = (9, 15, 21)


def code(layout):
    return ','.join(map(str, layout))


def check_menu(codes, gains):
    if (codes.ndim != 2 or codes.shape[1] != 4 or not len(codes)
            or not np.issubdtype(codes.dtype, np.integer)):
        raise ValueError('expected integer layouts with four columns')
    rows = [tuple(map(int, row)) for row in codes]
    if len(set(rows)) != len(rows):
        raise ValueError('duplicate layout')
    used = set()
    for a, p, b, q in rows:
        if not (0 <= a < len(gains) and p in POWERS and (
                (b, q) == (-1, 0) or (a < b < len(gains) and q in POWERS))):
            raise ValueError(f'bad layout {(a,p,b,q)}')
        used.add(a)
        if q:
            used.add(b)
    if any(not np.isfinite(gains[s]).all() for s in used):
        raise ValueError('missing or nonfinite gain in active layout')
    return rows


def checked_floor(args):
    """Bind site indexes, geometry, masks and baseline to the frozen cohort."""
    key = args.floor
    meta = read(args.graph/'manifest.json', MANIFEST)['files'][key]
    sweep = read(args.quality/'sweep.json', SWEEP)
    quality = read(args.quality/'quality.json', sweep['quality_sha'])
    decision = quality['decisions'][key]
    inp = read(args.quality/'input.json', quality['input_sha'])[key]
    if (digest(args.graph/(key+'.npz')) != meta['sha']
            or digest(inp['grid']) != inp['sha']):
        raise ValueError('graph or grid changed')
    xyz = np.load(inp['grid'], allow_pickle=False)
    p, e, tasks = load_floor(args.graph, key)
    if (xyz.shape != (len(p), 3) or sorted(tasks) != sorted(decision['kept'])
            or not tasks):
        raise ValueError('different grid or task cohort')
    path = args.out/'fine'/(key+'.npz')
    field_sha = digest(path)
    with np.load(path, allow_pickle=False) as z:
        gains, valid = z['gains'], z['valid']
        sites = z['sites'].tolist()
        if (str(z['grid_sha']) != inp['sha'] or gains.shape != (len(sites), len(p))
                or gains.dtype != np.float64 or valid.dtype != bool or valid.shape != (len(p),)
                or len(sites) != len(set(sites)) or len(sites) > 48
                or sites[:3] != sweep['sites'][key]
                or not set(sites).issubset(decision['usable_sites'])):
            raise ValueError('unexpected field sites, precision, or grid')
        menu = check_menu(z['codes'], gains)
    mask = read(args.quality/'valid_cells.json', MASK)
    if (digest(args.quality/'valid_cells.npz') != mask['mask_sha']
            or mask['quality_sha'] != sweep['quality_sha']):
        raise ValueError('unrecognized geometry mask')
    with np.load(args.quality/'valid_cells.npz', allow_pickle=False) as masks:
        if not np.array_equal(valid, masks[key]):
            raise ValueError('changed geometry mask')
    for tid, (u, _, line) in tasks.items():
        if np.vstack((p, u))[line, ::2].tolist() != inp['paths'][tid]:
            raise ValueError(f'changed geometric shortest path {key}:{tid}')
    header = dict(key=key, field_sha=field_sha, graph_sha=meta['sha'], source=SWEEP,
                  sites=sites, codes=[list(x) for x in menu], search_sha=digest(args.out/'search.so'))
    return header, inp, cKDTree(xyz[:, ::2]), (p, e, tasks), gains, valid, menu


def navigation(key, inp, shared):
    from wifinav_position import sources, scene
    from wifinav_v2_routes import legal

    floor, finder, nav = scene(sources()[0][key])
    if nav not in inp['files'].values():
        raise ValueError('mismatched navmesh')
    y = floor['floors'][key.split('.')[1]]['y']
    tol = floor['config']['floor_tolerance_m']

    @lru_cache(None)
    def shared_edge(a, b):
        return legal(finder, shared[a], shared[b], y, tol)

    def check(a, b, pts):
        if b < len(shared):
            return shared_edge(a, b)
        return legal(finder, pts[a], pts[b], y, tol)
    return check


def task(base, added, tree, gains, valid, lib, check, budget, menu):
    p, e, blocks = base
    u, extra, line = added
    points = np.vstack([p, u])
    native = points[line]
    baseline = pieces(native, tree)
    if line[0] != len(p) or line[-1] != len(points)-1:
        raise ValueError('endpoint mismatch')
    graph = None
    results, routes, known = {}, [], {}
    # Engine::configure reads the retained pointer on EVERY solve. Update
    # its rows in place. Do not reassign the array or copy inactive NaNs.
    active = np.zeros((3, len(valid)), dtype=np.float64)
    previous = [-1, -1]

    @lru_cache(None)
    def legal_local(a, b):
        return check(a, b, points)

    def make_graph():
        off, ids, d = blocks
        ex, idx, length = cuts(points, extra, tree)
        segments = np.r_[off, ex[1:]+off[-1]], np.r_[ids, idx], np.r_[d, length]
        g = Graph(lib, points, np.vstack([e, extra]), segments, active,
                  int(line[0]), int(line[-1]))
        if not np.shares_memory(active, g.data[-1]):
            g.close()
            raise RuntimeError('native solver did not retain gain buffer')
        return g

    try:
        for layout in menu:
            first, power, second, power2 = layout
            for slot, site in enumerate((first, second)):
                if site >= 0 and site != previous[slot]:
                    active[slot] = gains[site]
                    previous[slot] = site
            powers = power, power2, 0
            a = metric(baseline, active, valid, powers)
            rec = dict(state='same', base=a, strict=False, gap=0., path=-1, masked=a['masked']>0)
            results[code(layout)] = rec
            if not a['exposed']:
                continue
            if graph is None:
                graph = make_graph()
            while True:
                num, alt, stats = graph.solve(powers, a, budget)
                rec.update(mode=int(stats[1]), labels=int(stats[2]))
                if num <= 0:
                    rec['state'] = {-3:'same', 0:'over', -2:'budget', -4:'loop'}[num]
                    if num == 0 and a['peak'] <= 2.+EPS:
                        raise ValueError('lost feasible reference')
                    break
                if line[0] != alt[0] or line[-1] != alt[-1]:
                    raise ValueError('endpoint changed')
                key = alt.tobytes()
                if key not in known:
                    bad = [(i,j) for x,y in zip(alt,alt[1:])
                           for i,j in [(int(min(x,y)),int(max(x,y)))] if not legal_local(i,j)]
                    if bad:
                        edges = graph.data[1]
                        for i, j in bad:
                            edge, = np.flatnonzero((edges[:,0]==i) & (edges[:,1]==j))
                            lib.block_edge(graph.ptr, int(edge))
                        continue
                    xyz = points[alt]
                    gap = offset(native[:,::2], xyz[:,::2])[1]
                    known[key] = len(routes), simple(xyz[:,::2]), gap, pieces(xyz,tree)
                    routes.append(alt.tolist())
                ix, ok, gap, parts = known[key]
                b = metric(parts, active, valid, powers)
                if (abs(b['cost']-stats[0]) > TIE or b['peak'] > min(2.,a['peak'])+EPS
                        or b['length'] < a['length']-TIE or
                        (a['peak'] <= 2.+EPS and b['cost'] >= a['cost']-TIE+1.e-10)):
                    raise ValueError(('reference replay mismatch',layout,a,b,stats.tolist()))
                rec.update(state='change' if ok else 'loop', alt=b, gap=gap, path=ix,
                           masked=bool(a['masked'] or b['masked']))
                rec['strict'] = ok and not rec['masked'] and strict(a,b,gap)
                break
    finally:
        if graph:
            graph.close()
    for item in results.values():
        validate(item)
    return dict(layouts=results, paths=routes, base_ids=line.tolist())


def publish(dest, result):
    dest.parent.mkdir(exist_ok=True, parents=True)
    tmp = dest.with_suffix('.tmp.'+str(os.getpid()))
    tmp.write_text(json.dumps(result, sort_keys=True, allow_nan=False, separators=(',',':'))+'\n')
    try:
        os.link(tmp, dest)
    finally:
        tmp.unlink()


def run(args):
    key = args.floor
    if not 0<=args.part<args.parts:
        raise ValueError('part index')
    dest = (args.out/'solved'/(key+'.json') if args.parts==1 else
            args.out/'shards'/f'{key}.{args.parts}.{args.part}.json')
    if dest.exists():
        raise FileExistsError(dest)
    tic = time.monotonic()
    result, inp, tree, data, gains, valid, menu = checked_floor(args)
    p, e, tasks = data
    check = navigation(key, inp, p)
    blocks = cuts(p, e, tree)
    lib = library(args.out/'search.so')
    if len(lib.solve_path.argtypes)!=8:
        raise RuntimeError('solver ABI mismatch, require the coordinate flag argument')
    result.update(budget=args.budget, tasks={})
    print('start', key, len(tasks), len(menu), flush=True)
    for tid in sorted(tasks, key=int)[args.part::args.parts]:
        row = task((p,e,blocks), tasks[tid], tree, gains, valid, lib, check, args.budget, menu)
        result['tasks'][tid] = row
        print(key, tid, len(row['paths']), sum(v['strict'] for v in row['layouts'].values()),
              sum(v['state'] in ('budget','loop') for v in row['layouts'].values()),
              round(time.monotonic()-tic,2), flush=True)
    publish(dest, result)
    print('solved', key, len(tasks), round(time.monotonic()-tic,2), flush=True)


def parse(description, solve=False):
    parser = argparse.ArgumentParser(description=description)
    for name in ('quality','graph','out'):
        parser.add_argument(name, type=Path)
    parser.add_argument('floor')
    if solve:
        parser.add_argument('--part',type=int,default=0)
        parser.add_argument('--parts',type=int,default=1)
        parser.add_argument('--budget', type=int, default=2500000)
    return parser.parse_args()


if __name__ == '__main__':
    run(parse(__doc__, solve=True))
