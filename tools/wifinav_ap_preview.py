"""Geometry-only AP alternatives. Never change a scene, a transmitter or an evaluation row."""
import json
from pathlib import Path
import sys

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

KEYS = ('k1cupFYWXJ6.L2', 'VBzV5z6i1WS.L1', 'DYehNKdT76V.L1',
        'wcojb4TFT35.L1', 'cvZr5TUy5C5.L1')
PIN = 'e8386e64d01e7a6c318981cba8d8df5d1096ef7f58a056fa375e1781cd7e51b9'
PROBE = 'a5ca8238ed5a2d4a4d09d0a76bdd43b2a8c44d855e0e4e141d0d5f1b38039920'
STEP = .02
HEIGHT = 1.6
CLEAR = .10


def zones(grid, xz):
    """Label wide areas, propagate labels through the walkable mask only."""
    from scipy.sparse.csgraph import dijkstra
    from scipy.sparse import csr_matrix
    origin = grid.min(axis=0)
    cells = np.rint((grid-origin)/STEP).astype(int)
    assert np.max(abs(grid-origin-STEP*cells)) < 1e-5
    mask = np.zeros(cells.max(axis=0)+3, bool)
    mask[tuple((cells+1).T)] = True
    assert mask.sum() == len(cells)
    regions, _ = ndimage.label(ndimage.distance_transform_edt(mask)*STEP > .30)
    counts = np.bincount(regions.ravel())
    core = regions[tuple((cells+1).T)]
    seeds = np.flatnonzero((core > 0) & (counts[core] >= 250))
    ids = np.full(mask.shape, -1, int)
    ids[mask] = np.arange(len(cells))
    edges = []
    for axis in (0, 1):
        other = np.roll(ids, 1, axis=axis)
        both = (other >= 0) & mask
        edges.append(np.stack([ids[both], other[both]]))
    i, j = np.hstack(edges)
    graph = csr_matrix((np.ones(len(i)), (i, j)), shape=(len(cells),)*2)
    ordered = np.zeros(len(cells), int)
    ordered[ids[tuple((cells+1).T)]] = core
    labels = np.zeros(len(cells), int)
    if seeds.size:
        seed_ids = ids[tuple((cells[seeds]+1).T)]
        _, _, src = dijkstra(graph, directed=False, indices=seed_ids, min_only=True,
                             return_predecessors=True)
        labels[src >= 0] = ordered[src[src >= 0]]
    delta, near = cKDTree(grid).query(xz)
    return labels[ids[tuple((cells[near]+1).T)]], delta


def choose(xz, old, good, groups, areas):
    chosen = [old]
    for band in [0, 1, 2]*5:
        available = [i for i in np.flatnonzero(good) if i not in chosen and
                     np.min(np.linalg.norm(xz[chosen]-xz[i], axis=1)) >= 1.30-1e-5]
        if not available:
            break
        def priority(i):
            distance = np.min(np.linalg.norm(xz[chosen]-xz[i], axis=1))
            return groups[i] == band, areas[i] > 0 and areas[i] not in areas[chosen], round(distance, 5), -i
        chosen.append(int(max(available, key=priority)))
    return chosen


def check_mesh(scene, points):
    import mitsuba as mi
    from run_objectnav_ap_radio import floor_matches, habitat_to_glb, FLOOR_ALIGNMENT_TOLERANCE_M
    tol = FLOOR_ALIGNMENT_TOLERANCE_M
    ground = floor_matches(scene, points, tol)
    tube = habitat_to_glb(points, HEIGHT)
    tx = mi.Point3f(*tube.T)

    def cast(direction):
        hit = scene.ray_intersect(mi.Ray3f(tx, mi.Vector3f(*map(float, direction))))
        return np.asarray(hit.t).copy()

    down = cast((0, 0, -1))
    up = cast((0, 0, 1))
    gap = np.minimum(up, down)
    for t in np.arange(16)*np.pi/8:
        gap = np.minimum(gap, cast((np.cos(t), np.sin(t), 0.)))
    return ground, abs(down-HEIGHT) <= tol, gap >= CLEAR, np.isfinite(up)


def collect(key, records, info, folder):
    from run_objectnav_ap_radio import physical_mesh
    from wifinav_val_complete import BASE, ROOT, load, checked, digest
    s, fid = key.split('.')
    name = s+'.pool.json'
    pool = load(checked(BASE/name, records[s][name]))['floors'][fid]['candidates']
    assert info['sha'] == records[s]['radio01/'+s+'.geometry.json']
    g = load(checked(ROOT/info['geometry'], info['sha']))
    old, = g['floors'][fid]['candidates']
    assert old['xyz'] == info['ap'] and g['config']['ap_height_above_floor_m'] == HEIGHT
    original, = [i for i, a in enumerate(pool) if a['xyz'] == old['xyz']]
    xyz = np.array([a['xyz'] for a in pool])
    xz = xyz[:, ::2]
    grid = np.load(checked(folder/'grids'/(key+'.npy'), info['grid']))
    areas, delta = zones(grid[:, ::2], xz)
    asset = ROOT/'data/scene_datasets'/g['source_ref']
    ground, vertical, space, overhead = check_mesh(physical_mesh(asset)[0], xyz)
    assert ground.sum() == g['ap_floor_validation'][fid]['matched']
    checks = dict(ground=ground, vertical=vertical, space=space, overhead=overhead,
                  on_map=delta <= .03, level=abs(xyz[:, 1]-info['y']) <= .28)
    good = np.logical_and.reduce(list(checks.values()))
    bands = np.full(len(pool), -1)
    for j, ids in enumerate(np.array_split(np.flatnonzero(ground), 3)):
        bands[ids] = j
    chosen = choose(xz, original, good, bands, areas)
    def record(i):
        return dict(rank=i+1, xyz=pool[i]['xyz'], band=int(bands[i]), area=int(areas[i]),
                    failed=[k for k, arr in checks.items() if not arr[i]],
                    distance=float(np.linalg.norm(xz[i]-xz[original])))
    assert all(good[i] for i in chosen[1:])
    return dict(points=[record(i) for i in chosen], total=len(pool), passing=int(good.sum()),
                rejected=[record(int(i)) for i in np.flatnonzero(~good)], grid=info['grid'],
                pool=records[s][name], asset=digest(asset), geometry=info['sha'])


def main(out):
    from wifinav_val_complete import BASE, SETTINGS, ROOT, checked, commit, load
    evidence = load(checked(ROOT/'runtime/diagnostics/wifinav_detour_20261217/evidence02.json', PROBE))
    folder = ROOT/'runtime/diagnostics/wifinav_grid2_20261215/run01/val'
    m = load(checked(folder/'manifest.json', PIN))
    floor = load(checked(folder/'grid.json', m['grid']))['floors']
    data = load(checked(BASE/'audit01/manifest.json', SETTINGS['source']))
    records = {s['scene']: s['files'] for s in data['scenes']}
    result = dict(commit=commit(), manifest=PIN, source=SETTINGS['source'], probe=PROBE,
                  height=HEIGHT, clearance=CLEAR, floors={})
    out.mkdir(parents=True, exist_ok=False)
    for key in KEYS:
        assert evidence['floors'][key]['group'] == 'probe'
        f = collect(key, records, floor[key], folder)
        print(key, f['passing'], f['total'], len(f['points']), f['points'][0]['failed'], flush=True)
        result['floors'][key] = f
    (out/'sites.json').write_text(json.dumps(result, allow_nan=False))


if __name__ == '__main__':
    main(Path(sys.argv[1]))
