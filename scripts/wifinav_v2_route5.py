"""WiFiNav v2 fixed-endpoint 5 cm overlay. Immutable original manifests and labels."""
import argparse
import base64
import math
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from wifinav_v2_train import ROOT, commit, digest, load, save

CONFIG = dict(grid_m=.05, radio_m=.10, severe=-75, weak=-67, continuous_limit_m=2.,
              integration='nearest_site_intersections', unit_m=1e-9, passes=2,
              chord_m=2.25, arc_m=4., old_graph=True, include_visibility_audit=True)
PINS = {'train': ('audit03', '77b94d93e2657624d176f1ae968889913a121a31fd079f64542a5cee303139f5'),
        'val': ('audit01', 'ddd23ee0ac45bf1215ca0a3209fb108fdbb88546281cf1017b1b24d17874a921')}


def key(a, b):
    return (a, b) if a < b else (b, a)


def solve_verified(search, valid, trusted):
    """The tentative graph is a superset. Remove only proven illegal links."""
    blocked = set()
    while True:
        path, cost = search(blocked)
        new = set()
        for a, b in zip(path, path[1:]):
            pair = key(a, b)
            if pair not in trusted:
                if valid(*pair):
                    trusted.add(pair)
                else:
                    new.add(pair)
        if not new:
            return path, cost, blocked
        assert not new & blocked
        blocked.update(new)


def score(parts):
    from check_wifinav_cell_boundaries import metrics
    return tuple(round(x*1e9) for x in metrics(parts)[:3])


def weights(field, p, edges):
    from check_wifinav_cell_boundaries import cells
    result = []
    for i in range(0, len(edges), 4096):
        group = edges[i:i+4096]
        z = cells(p, group, field.tree, field.db)
        result.extend(score(z[key(*e)]) for e in group)
    return result


def measure(field, points):
    import numpy as np
    from check_wifinav_cell_boundaries import cells, metrics
    links = [(i, i+1) for i in range(len(points)-1)]
    parts = cells(points, links, field.tree, field.db)
    intervals = [pair for e in links for pair in parts[e] if pair[1] > 0]
    severe, weak, length, missing, longest = metrics(intervals)
    known = metrics([(v if np.isfinite(v) else 0., d) for v,d in intervals])[-1]
    quant = [sum(c) for c in zip(*(score(parts[e]) for e in links))]
    return dict(length=length, severe=severe, weak=weak, no_path=missing,
                longest=longest, known_longest=known, cost=quant)


def lattice(finder, floor, tol, old):
    """Anchor the fine grid to the actual Habitat 5 cm raster, keeping the legacy subgraph."""
    import numpy as np
    from scipy.spatial import cKDTree
    info = floor['map']
    step = info['meters_per_pixel']
    assert abs(step-CONFIG['grid_m']) < 1e-7
    height, width = info['height'], info['width']
    mask = np.unpackbits(np.frombuffer(base64.b64decode(info['walkable_bits']), dtype='u1'),
                         count=height*width).reshape(height, width)
    x, z = info['first_center_xz']
    y = floor['y']
    positions = list(old['points'])
    edges = [tuple(e) for e in old['edges']]
    ids = {}
    offset = len(positions)
    for i,j in zip(*np.nonzero(mask)):
        ax, az = x+j*step, z+i*step
        point = finder.snap_point(np.array([ax, y, az], dtype=np.float32))
        if (np.isfinite(point).all() and abs(point[1]-y) <= tol
                and math.hypot(point[0]-ax, point[2]-az) <= .025):
            ids[int(i),int(j)] = len(positions)
            positions.append(point.tolist())
    assert ids
    for (i,j), u in ids.items():
        for di,dj in [(0,1),(1,-1),(1,0),(1,1)]:
            v = ids.get((i+di,j+dj))
            if v is not None:
                edges.append((u,v))
    p = np.array(positions)
    tree = cKDTree(p[offset:])
    # Connect old junctions to the fine grid without moving them.
    for u, ns in enumerate(tree.query_ball_point(p[:offset], .076)):
        edges.extend((u, offset+v) for v in sorted(ns))
    return p, edges, tree


def shortcuts(p, path):
    """Bound the number of visibility proposals on long, densely sampled paths."""
    total = [0.]
    for a,b in zip(path, path[1:]):
        total.append(total[-1]+math.dist(p[a],p[b]))
    for i,a in enumerate(path):
        for j in range(i+2, len(path)):
            arc = total[j]-total[i]
            if arc > CONFIG['arc_m']:
                break
            if arc > .5 and j != len(path)-1 and (j-i)%3:
                continue
            b = path[j]
            chord = math.dist(p[a], p[b])
            if .001 < chord <= CONFIG['chord_m'] and arc-chord > 1e-6:
                yield key(a,b)


def plan(shared, task, raw):
    import numpy as np
    from audit_objectnav_benchmark import physical_check
    from audit_wifinav_route20 import extra_links
    from check_objectnav_graph_optimum import independent_cost
    from connectivity_vln.benchmark.constrained_route import lexicographic_route
    from wifinav_v2_routes import legal
    finder, y, tol, field, base, grid, original, edges, costs, neighbors = shared
    p = np.vstack((base, task['local']))
    start, goal = len(base), len(p)-1
    assert np.array_equal(p[[start,goal]],np.array(raw['native'])[[0,-1]])
    geo = list(range(start, goal+1))

    def remap(n):
        return n if n < original else n + start-original

    prior = [remap(n) for n in task['solutions'][0]['path']]
    assert prior[0] == start and prior[-1] == goal
    additions = [key(remap(u),remap(v)) for u,v in task['edges']]
    trusted = set(additions)
    # The old graph and its previously defined visibility challenge are both
    # subsets. No task IDs, outcomes or audit answers are used for proposals.
    local = np.vstack((base[:original], task['local']))
    old_routes = [list(range(original, len(local)))]+[sol['path'] for sol in task['solutions']]
    # A failed no-sliding check is already a sufficient reason to reject a
    # link. Do it before expensive radio integration and repeated searches.
    def clear(a, b):
        for u,v in ((a,b),(b,a)):
            q = finder.try_step_no_sliding(u,v)
            if not math.hypot(q[0]-v[0],q[2]-v[2]) <= .01:
                return False
        return True

    for i,j in extra_links(local, old_routes, set(), clear):
        a,b = remap(i),remap(j)
        if (a,b) in trusted or (b < start and any(v==b for v,_ in neighbors[a])):
            continue
        additions.append((a,b))
    seen = set(additions)
    for i, near in enumerate(grid.query_ball_point(p[start:], .105)):
        for v in sorted(near):
            additions.append((original+v, start+i))
    seen.update(additions)
    # Only task-specific neighbor lists are changed. Restore them before the next task.
    nbase = len(edges)
    sizes = {}
    neighbors.extend([] for _ in geo)
    blocked = set()

    def search(rejected):
        for a,b in rejected-blocked:
            for u,v in ((a,b),(b,a)):
                if u not in sizes:
                    sizes[u] = neighbors[u]
                neighbors[u] = [(v1,k) for v1,k in neighbors[u] if v1!=v]
        blocked.update(rejected)
        triples, cost = lexicographic_route(neighbors, costs, start, goal)
        return [start]+[b for _,b,_ in triples], cost

    def allowed(u,v):
        return legal(finder,p[u],p[v],y,tol)

    def extend(more):
        costs.extend(weights(field, p, more))
        for a,b in more:
            for u,v in ((a,b),(b,a)):
                if u not in sizes:
                    sizes[u] = neighbors[u]
                    neighbors[u] = list(neighbors[u])
                neighbors[u].append((v,len(edges)))
            edges.append((a,b))

    extend(additions)
    for k in range(CONFIG['passes']+1):
        # Exclude already rejected pairs on every subsequent search.
        path, best, _ = solve_verified(search, allowed, trusted)
        if k == CONFIG['passes']:
            break
        more = []
        for a,b in sorted(set(shortcuts(p,path)) - seen - blocked):
            seen.add((a,b))
            if a < start and b < start and any(v==b for v,_ in neighbors[a]):
                continue
            # Only a cheap rejection here. Full bidirectional physical verification follows.
            if clear(p[a],p[b]):
                more.append((a,b))
        if not more:
            break
        extend(more)
    if blocked:
        skip = {i for i,e in enumerate(edges) if key(*e) in blocked}
        e2 = [e for i,e in enumerate(edges) if i not in skip]
        c2 = [c for i,c in enumerate(costs) if i not in skip]
    else:
        e2, c2 = edges, costs
    assert independent_cost(len(p),e2,c2,start,goal) == best
    old = measure(field,p[prior])
    straight = measure(field,p[geo])
    assert best <= tuple(old['cost']) and best <= tuple(straight['cost'])
    if best == tuple(straight['cost']):
        path = geo
    elif best == tuple(old['cost']):
        path = prior
    physical_check(finder,p[path].tolist(),y,tol)
    result = measure(field,p[path])
    assert tuple(result['cost']) == best
    summary = dict(row=raw['source_row'],floor=raw['floor'],category=raw['category'],
                   reference_m=raw['spl_reference_m'],geo=straight,old=old,radio=result,
                   legacy_longest=task['solutions'][0]['radio']['longest'],
                   route=p[path].tolist(),path=path,extra=edges[nbase:],blocked=sorted(blocked))
    for n, original_neighbors in sizes.items():
        neighbors[n] = original_neighbors
    del neighbors[start:], edges[nbase:], costs[nbase:]
    return summary


def build(job):
    import habitat_sim
    import numpy as np
    from wifinav_v2_routes import Field
    from solve_objectnav_rssi_graph import navigation_mesh_path
    base, root, radio, routes, rec, fid, rows = job
    scene = rec['scene']
    started = time.monotonic()

    def source(name):
        assert digest(base/name) == rec['files'][name]
        return base/name

    g = load(source(f'{radio}/{scene}.geometry.json'))
    r = load(source(f'{routes}/{scene}.routes.json'))
    old = r['floors'][fid]
    channel = f'{radio}/{scene}.{fid}.npz'
    field = Field(base/channel, dict(sha256=rec['files'][channel]))
    floor, tol = g['floors'][fid], g['config']['floor_tolerance_m']
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(g)))
    p, edges, grid = lattice(finder, floor, tol, old)
    costs = weights(field,p,edges)
    adj = [[] for _ in p]
    for k,(a,b) in enumerate(edges):
        adj[a].append((b,k))
        adj[b].append((a,k))
    shared = finder, floor['y'], tol, field, p, grid, len(old['points']), edges, costs, adj
    stem = scene+'.'+fid
    graph = root/(stem+'.npz')
    with graph.open('xb') as f:
        np.savez(f, points=p, edges=np.array(edges,dtype='i4'), costs=np.array(costs,dtype='i8'))
    tasks = []
    for raw in g['tasks']:
        row = raw['source_row']
        if raw['floor']==fid and (rows is None or row in rows):
            tasks.append(plan(shared,r['tasks'][str(row)],raw))
    assert tasks
    path = root/(stem+'.json')
    save(path, dict(scene=scene,floor=fid,partition=rec.get('partition','val'),
                    graph_sha=digest(graph),fine_nodes=grid.n,tasks=tasks))
    print(stem, len(tasks), grid.n, round(time.monotonic()-started,2), flush=True)
    return stem, digest(path)


def prepare(base, split, pilot):
    from audit_wifinav_route20 import draw
    loc, pin = PINS[split]
    manifest = base/loc/'manifest.json'
    assert digest(manifest) == pin
    m = load(manifest)
    selected = draw(base) if pilot else None
    jobs = []
    for rec in m['scenes']:
        scene = rec['scene']
        if selected and not any(t['scene']==scene for t in selected):
            continue
        name = m['radio_dir']+'/'+scene+'.geometry.json'
        assert digest(base/name)==rec['files'][name]
        g = load(base/name)
        for fid in g['floors']:
            wanted = [t['source_row'] for t in g['tasks'] if t['floor']==fid]
            if selected:
                wanted = [t['row'] for t in selected if (t['scene'],t['floor'])==(scene,fid)]
            if wanted:
                size = sum(bin(b).count('1') for b in base64.b64decode(
                    g['floors'][fid]['map']['walkable_bits'])) * (len(wanted)+3)
                jobs.append((size,rec,fid,wanted))
    return m,sorted(jobs,key=lambda x:-x[0])


def main(a):
    base, root = a.base.resolve(),a.out.resolve()
    assert ROOT/'runtime' in root.parents and (not a.pilot or a.split=='train')
    m, jobs = prepare(base,a.split,a.pilot)
    root.mkdir()
    meta = dict(version='wifinav-v2-route5',commit=commit(),script_sha=digest(Path(__file__)),
                source=str(base.relative_to(ROOT)),source_sha=PINS[a.split][1],
                split=a.split,pilot=a.pilot,config=CONFIG,
                tasks={rec['scene']+'.'+fid:rows for _,rec,fid,rows in jobs})
    assert sum(map(len,meta['tasks'].values()))==(20 if a.pilot else 10000 if a.split=='train' else 1000)
    save(root/'protocol.json',meta)
    results = {}
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        futures = [pool.submit(build,(base,root,m['radio_dir'],m['routes_dir'],rec,fid,rows))
                   for _,rec,fid,rows in jobs]
        for future in as_completed(futures):
            name, sha = future.result()
            results[name] = sha
    assert set(results)==set(meta['tasks'])
    save(root/'manifest.json',dict(protocol=digest(root/'protocol.json'),files=dict(sorted(results.items()))))
    print('FINISHED',digest(root/'manifest.json'),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--split',choices=['train','val'],required=True)
    parser.add_argument('--pilot',action='store_true')
    parser.add_argument('--workers',type=int,default=8)
    if not __debug__:
        raise RuntimeError('Enable assertions')
    main(parser.parse_args())
