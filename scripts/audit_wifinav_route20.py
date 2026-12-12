"""Read-only random audit of WiFiNav Train 10k. No planner or stored edge weights used."""
import argparse
from collections import deque
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def draw(batch):
    import json,hashlib
    idx=batch/'package03/index.json'
    assert sha(idx)=='9795b71f1692bb309d60b5772e23757e321de3cb4626c0582d21763d521d99ff'
    files=json.loads(idx.read_bytes())['files']
    rows=[]
    for part in ('train','calibration','held'):
        path=idx.parent/(part+'.jsonl')
        assert sha(path)==files[path.name]
        rows.extend(map(json.loads,path.read_text().splitlines()))
    assert len(rows)==len({(t['scene'],t['row']) for t in rows})==10000
    return sorted(rows,key=lambda t:hashlib.sha256(f"20261212:{t['scene']}:{t['row']}".encode()).digest())[:20]


def link(a, b):
    return (a, b) if a < b else (b, a)


def certify(n, edges, costs, start, goal):
    """Queue Bellman-Ford from goal. Verify every triangle inequality and a tight witness."""
    assert len(edges) == len(costs)
    adj = [[] for _ in range(n)]
    for (a, b), cost in zip(edges, costs):
        assert 0 <= cost[0] <= cost[1] <= cost[2]
        adj[a].append((b, cost))
        adj[b].append((a, cost))
    dist, parent = [None]*n, [None]*n
    dist[goal] = (0, 0, 0)
    queue, active = deque([goal]), {goal}
    while queue:
        u = queue.popleft()
        active.remove(u)
        x, y, z = dist[u]
        for v, (a, b, c) in adj[u]:
            alt = (x+a, y+b, z+c)
            if dist[v] is None or alt < dist[v]:
                dist[v], parent[v] = alt, u
                if v not in active:
                    queue.append(v)
                    active.add(v)
    for u, d in enumerate(dist):
        if d is not None:
            for v, (a, b, c) in adj[u]:
                assert dist[v] <= (d[0]+a, d[1]+b, d[2]+c)
    assert dist[start] is not None
    path = [start]
    while path[-1] != goal:
        path.append(parent[path[-1]])
        assert len(path) <= n
    return path, dist[start]


def edge_values(tree, db, p, edges, interval):
    """Independent midpoint quadrature, in the stored edge orientation."""
    import numpy as np
    weights = []
    for i in range(0, len(edges), 2048):
        ab = np.asarray(edges[i:i+2048])
        a = p[ab[:, 0]]
        delta = p[ab[:, 1]] - a
        length = np.sqrt((delta**2).sum(axis=1))
        n = np.maximum(1, np.ceil(length/interval).astype(int))
        unit = np.ceil(1e6*(length/n)).astype('int64')
        row = np.arange(len(n)).repeat(n)
        pos = np.arange(len(row)) - (n.cumsum()-n)[row]
        xyz = a[row]+delta[row]*((pos+.5)/n[row])[:, None]
        signal = db[tree.query(xyz[:, [0, 2]])[1]]
        severe, weak = [np.bincount(row[~(signal >= k)], minlength=len(n)) for k in (-75, -67)]
        weights.extend(zip((severe*unit).tolist(), (weak*unit).tolist(), (n*unit).tolist()))
    return weights


def bill(path, table):
    total = [0, 0, 0]
    for a, b in zip(path, path[1:]):
        for i, x in enumerate(table[link(a, b)]):
            total[i] += x
    return tuple(total)


def extra_links(p, routes, original, allow):
    """Same vertices. Try new visibility links, no RSSI or outcome filtering."""
    import numpy as np
    from scipy.spatial import cKDTree
    anchors = sorted(set().union(*routes))
    near = sorted(set().union(*cKDTree(p).query_ball_point(p[anchors], .25)))
    proposals = set()
    for ids, radius in ((anchors, 3.), (near, .49)):
        for a, b in cKDTree(p[ids]).query_pairs(radius):
            proposals.add(link(ids[a], ids[b]))
    return [(a, b) for a, b in sorted(proposals-original)
            if np.linalg.norm(p[a]-p[b]) > .001 and allow(p[a], p[b])]


def check(item):
    import habitat_sim
    import numpy as np
    from scipy.spatial import cKDTree
    from audit_objectnav_benchmark import physical_check
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_v2_routes import legal

    batch, rec, files = item
    s, f, row = rec['scene'], rec['floor'], rec['row']

    def checked(path):
        assert sha(batch/path) == files[path]
        return batch/path

    geom = json.loads(checked(f'radio02/{s}.geometry.json').read_bytes())
    saved = json.loads(checked(f'routes03/{s}.routes.json').read_bytes())
    with np.load(checked(f'radio02/{s}.{f}.npz')) as data:
        tree = cKDTree(data['xyz'][:, [0, 2]])
        db = data['clean']
    floor, task = saved['floors'][f], saved['tasks'][str(row)]
    raw = next(t for t in geom['tasks'] if t['source_row'] == row)
    assert (raw['category'], raw['floor']) == (rec['category'], f)
    p = np.array(floor['points']+task['local'], dtype=float)
    edges = [tuple(e) for e in floor['edges']+task['edges']]
    start, goal = len(floor['points']), len(p)-1
    assert np.array_equal(p[[start, goal]], np.array(raw['native'])[[0, -1]])
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(geom)))
    y, tol = geom['floors'][f]['y'], geom['config']['floor_tolerance_m']
    native = habitat_sim.ShortestPath()
    native.requested_start, native.requested_end = p[start].astype('f'), p[goal].astype('f')
    assert finder.find_path(native)
    diff = float(native.geodesic_distance) - raw['reference_m']
    reference = list(range(start, goal+1))
    physical_check(finder, p[reference].tolist(), y, tol)
    results, anchors = [], [reference]
    for step, sol in zip((.01875, .0375), task['solutions']):
        assert sol['step'] == step
        path = sol['path']
        assert (path[0], path[-1]) == (start, goal)
        physical_check(finder, p[path].tolist(), y, tol)
        cost = edge_values(tree, db, p, edges, step)
        table = {link(*e): v for e, v in zip(edges, cost)}
        witness, best = certify(len(p), edges, cost, start, goal)
        assert bill(witness, table) == best
        actual, geo = bill(path, table), bill(reference, table)
        results.append(dict(step=step, best=best, reported=sol['objective'], actual=actual,
                            geo=geo, match=actual == best == tuple(sol['objective'])
                            and geo == tuple(sol['baseline'])))
        anchors.append(path)
    assert len(results) == 2
    extra = extra_links(p, anchors, set(table), lambda a, b: legal(finder, a, b, y, tol))
    all_edges = edges + extra
    comparisons, new_links = [], set(extra)
    for step in (.01875, .0046875):
        prices = edge_values(tree, db, p, all_edges, step)
        table = {link(*e): v for e, v in zip(all_edges, prices)}
        path, best = certify(len(p), all_edges, prices, start, goal)
        assert bill(path, table) == best
        physical_check(finder, p[path].tolist(), y, tol)
        comparisons.append(dict(step=step, path=path, best=best, original=bill(anchors[1], table),
                                added=sum(link(a, b) in new_links for a, b in zip(path, path[1:]))))
    paths = [reference, anchors[1], comparisons[0]['path'], comparisons[1]['path']]
    # Hold each candidate fixed, then remeasure in the direction actually travelled.
    measures = {}
    for step in (.01875, .0046875, .001171875):
        measures[str(step)] = [measure(p[path], tree, db, step) for path in paths]
    return dict(**rec, vertices=len(p), edges=len(edges), added=len(extra), native_delta=diff,
                reference=raw['reference_m'], checks=results, comparisons=comparisons,
                measures=measures, routes=[p[path].tolist() for path in paths])


def measure(points, tree, db, step):
    import numpy as np
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    counts = np.maximum(1, np.ceil(lengths/step).astype(int))
    mids = np.concatenate([a+(b-a)*((np.arange(n)+.5)/n)[:, None]
                           for a, b, n in zip(points, points[1:], counts)])
    lengths = np.repeat(lengths/counts, counts)
    v = db[tree.query(mids[:, [0, 2]])[1]]
    severe = ~(v >= -75)
    spans = np.where(np.diff(np.r_[False, severe, False]))[0].reshape(-1, 2)
    return [float(lengths[mask].sum()) for mask in
            (severe, ~(v >= -67), np.ones(len(v), bool), np.isnan(v))] + [
                max((float(lengths[i:j].sum()) for i, j in spans), default=0.)]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--workers', type=int, default=6)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('Enable assertions')
    manifest = args.batch/'audit03/manifest.json'
    assert sha(manifest) == '77b94d93e2657624d176f1ae968889913a121a31fd079f64542a5cee303139f5'
    scenes = {s['scene']: s['files'] for s in json.loads(manifest.read_bytes())['scenes']}
    tasks = draw(args.batch)
    args.out.mkdir(exist_ok=False)
    receipt = dict(commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
                   script_sha=sha(Path(__file__)), manifest=sha(manifest), tasks=tasks)
    (args.out/'draw.json').write_text(json.dumps(receipt, indent=2))
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(check, [(args.batch, t, scenes[t['scene']]) for t in tasks]))
    (args.out/'audit.json').write_text(json.dumps(rows, allow_nan=False))
    for i, r in enumerate(rows, 1):
        print(i, r['scene'], r['row'], r['native_delta'], [c['match'] for c in r['checks']],
              r['added'], r['checks'][0]['actual'], r['comparisons'][0]['best'])
