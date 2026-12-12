"""Recheck fixed 20-task audit with segment/cell intersections, without midpoint sampling."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from math import dist
from pathlib import Path
import subprocess
from audit_wifinav_route20 import sha, draw, certify, bill, link, extra_links


def spans(a, b, sites):
    """Lower envelope of squared distances along a chord after cancelling common t^2."""
    x, z = a
    dx, dz = b[0]-x, b[1]-z
    lines = sorted(((2*((x-u)*dx+(z-v)*dz), (x-u)**2+(z-v)**2, idx)
                    for idx, u, v in sites), key=lambda l: (-l[0], l[1], l[2]))
    hull = []
    for slope, intercept, index in lines:
        if hull and slope == hull[-1][0]:
            continue
        while hull:
            m, c, _, start = hull[-1]
            t = (intercept-c)/(m-slope)
            if t > start:
                break
            hull.pop()
        hull.append((slope, intercept, index, t if hull else -float('inf')))
    for i, (_, _, index, lo) in enumerate(hull):
        hi = hull[i+1][3] if i+1 < len(hull) else 1.
        width = min(hi, 1.)-max(lo, 0.)
        if width > 0:
            yield index, width


def cells(p, edges, tree, db):
    import numpy as np
    # A nearest site anywhere on a chord must be within nearest(mid)+length of mid.
    sites = tree.data.tolist()
    coords = p[:, [0, 2]]
    values = db.tolist()
    out = {}
    for start in range(0, len(edges), 512):
        batch = edges[start:start+512]
        ij = np.asarray(batch)
        u, v = coords[ij[:, 0]], coords[ij[:, 1]]
        mid = .5*(u+v)
        radius = tree.query(mid)[0]+np.linalg.norm(v-u, axis=1)+1e-9
        for (i, j), ids in zip(batch, tree.query_ball_point(mid, radius)):
            length = dist(p[i], p[j])
            key = link(i, j)
            a, b = (coords[k].tolist() for k in key)
            parts = [(values[k], width*length) for k, width in
                     spans(a, b, [(k, *sites[k]) for k in ids])]
            assert abs(sum(d for _, d in parts)-length) < 1e-8
            out[key] = parts
    return out


def metrics(parts):
    severe = weak = length = unknown = longest = run = 0.
    for val, d in parts:
        length += d
        if val != val:
            unknown += d
        if not val >= -67:
            weak += d
        if not val >= -75:
            severe += d
            run += d
            longest = max(longest, run)
        elif d > 0:
            run = 0.
    return [severe, weak, length, unknown, longest]


def summarize(path, parts):
    return metrics((v, d) for a, b in zip(path, path[1:])
                   for v, d in (parts[a, b] if a < b else reversed(parts[b, a])))


def run(item):
    import habitat_sim
    import numpy as np
    from scipy.spatial import cKDTree
    from wifinav_v2_routes import legal
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from audit_objectnav_benchmark import physical_check
    base, record, files = item
    s, f = record['scene'], record['floor']

    def verified(relative):
        assert sha(base/relative) == files[relative]
        return base/relative

    g = json.loads(verified(f'radio02/{s}.geometry.json').read_bytes())
    data = json.loads(verified(f'routes03/{s}.routes.json').read_bytes())
    with np.load(verified(f'radio02/{s}.{f}.npz')) as signal:
        tree = cKDTree(signal['xyz'][:, [0, 2]])
        db = signal['clean']
    floor = data['floors'][f]
    task = data['tasks'][str(record['row'])]
    p = np.array(floor['points']+task['local'], dtype=float)
    edges = [tuple(e) for e in floor['edges']+task['edges']]
    begin, end = len(floor['points']), len(p)-1
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(g)))
    y, tol = g['floors'][f]['y'], g['config']['floor_tolerance_m']
    geo = list(range(begin, end+1))
    orig, second = [sol['path'] for sol in task['solutions']]
    extra = extra_links(p, [geo, orig, second], {link(*e) for e in edges},
                        lambda a, b: legal(finder, a, b, y, tol))
    assert len(extra) == record['added']
    full = edges+extra
    parts = cells(p, full, tree, db)
    # Round each integrated edge once, to nanometres, for deterministic comparisons.
    weights = {k: tuple(round(1e9*v) for v in metrics(z)[:3]) for k, z in parts.items()}
    routes = {'geo': geo, 'provided': orig, 'extra_mid': record['comparisons'][0]['path']}
    for name, graph in [('same_graph', edges), ('expanded', full)]:
        path, cost = certify(len(p), graph, [weights[link(*e)] for e in graph], begin, end)
        assert bill(path, weights) == cost
        routes[name] = path
    for path in routes.values():
        assert path[0] == begin and path[-1] == end
        physical_check(finder, p[path].tolist(), y, tol)
    return dict(scene=s, floor=f, row=record['row'], partition=record['partition'],
                metrics={k: summarize(path, parts) for k, path in routes.items()},
                paths={k: p[path].tolist() for k, path in routes.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path)
    parser.add_argument('audit', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--workers', type=int, default=6)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('Enable assertions')
    m = args.batch/'audit03/manifest.json'
    assert sha(m) == '77b94d93e2657624d176f1ae968889913a121a31fd079f64542a5cee303139f5'
    scenes = {s['scene']: s['files'] for s in json.loads(m.read_bytes())['scenes']}
    records = json.loads(args.audit.read_bytes())
    sample = draw(args.batch)
    assert len(records) == len(sample) and all(
        all(record[k] == v for k, v in t.items()) for t, record in zip(sample, records))
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        result = list(pool.map(run, [(args.batch, r, scenes[r['scene']]) for r in records]))
    with args.out.open('x') as stream:
        json.dump(dict(commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
                       audit=sha(args.audit), manifest=sha(m), rows=result), stream, allow_nan=False)
