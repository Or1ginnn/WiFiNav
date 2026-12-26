"""Check AP47's immutable inputs and build a separate, fail-closed quality manifest.

Run from the project root. The patch files stay with the licensed scene data.
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

DEFAULT_GRID = Path('runtime/diagnostics/wifinav_grid2_20261215/run01/val')
DEFAULT_AP = Path('runtime/diagnostics/wifinav_ap47_val1000_20261221_run01')
STEP = .02
SUPPORT = .30
REVIEW_SPAN = .36  # screening threshold only, not a robot physics parameter


def sha(file):
    with file.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def checked(file, digest):
    if sha(file) != digest:
        raise ValueError(f'input hash mismatch: {file}')
    return file


def save(file, data):
    payload = json.dumps(data, sort_keys=True, allow_nan=False, separators=(',', ':')) + '\n'
    if file.exists() and file.read_text() == payload:
        return
    with file.open('x') as out:
        out.write(payload)


def load(file):
    return json.loads(file.read_bytes())


def prepare(args):
    root, grid, out = args.ap, args.grid, args.out
    out.mkdir(exist_ok=True, parents=True)
    manifest = load(root/'inventory.json')
    info = load(grid/'grid.json')['floors']
    records = {}
    for i, keys in enumerate(manifest['waves']):
        wave = root/f'wave{i:02d}'
        seal = load(wave/'freeze.json')
        screen = load(checked(wave/'screen.json', seal['screen']))
        fine = load(checked(wave/'fine/pool.json', seal['fine']))
        pool = load(checked(wave/'screen/pool.json', screen['pool']))
        if (fine['screen'] != seal['screen'] or screen['choices'] != fine['choices']
                or set(keys) != set(pool['floors']) or pool['inventory'] != sha(root/'inventory.json')):
            raise ValueError(f'unsealed inputs {wave}')
        for key in keys:
            b = pool['floors'][key]
            picked = fine['choices'][key]
            sites = {str(j['site']['rank']): j['site']['xyz']
                     for j in pool['jobs'].values() if j['floor'] == key}
            job = pool['jobs'][key+'.'+b['anchor']]
            if (key in records or not set(picked['sites']) <= sites.keys()
                    or not set(picked['picks'].values()) <= set(picked['sites'])
                    or set(picked['picks']) != set(b['lines'])
                    or set(b['lines']) != set(manifest['floors'][key]['rows'])
                    or b['rx2'] != info[key]['grid'] or job['geometry'] != info[key]['sha']):
                raise ValueError(key)
            g = load(checked(Path(info[key]['geometry']), job['geometry']))
            files = {k: v for k, v in g['source_sha256'].items() if k.startswith('data/scene_datasets/')}
            nav = g.get('navmesh') or str((Path('data/scene_datasets')/g['source_ref']).with_suffix('.navmesh'))
            files[nav] = g['source_sha256'][nav]
            if (files[nav] != job['mesh']
                    or g['config']['ap_height_above_floor_m'] != 1.6
                    or g['config']['rx_height_above_floor_m'] != .6):
                raise ValueError(f'source geometry or heights differ: {key}')
            records[key] = dict(wave=i, freeze=seal, sites=sites, selected=picked['sites'],
                                anchor=b['anchor'], picks=picked['picks'], files=files,
                                grid=str(grid/'grids'/(key+'.npy')), sha=b['rx2'], n=b['n2'],
                                paths={j:r['xy'] for j,r in b['lines'].items()})
    if set(records) != set(manifest['floors']) or sum(len(r['paths']) for r in records.values()) != 1000:
        raise ValueError('incomplete AP47 inventory')
    save(out/'input.json', records)
    print(*sorted({k.split('.')[0] for k in records}), sep='\n')


def mesh(file, semantic=False):
    from run_objectnav_ap_radio import read_accessor, root_mesh_nodes
    data = file.read_bytes()
    magic, ver, size, n, tag = struct.unpack_from('<4s4I', data)
    if ((magic, ver, size, tag) != (b'glTF', 2, len(data), 0x4E4F534A)
            or struct.unpack_from('<2I', data, 20+n) != (len(data)-28-n, 0x004E4942)):
        raise ValueError(f'bad GLB {file}')
    doc = json.loads(data[20:20+n])
    buf = memoryview(data)[28+n:]
    tri, colors = [], []
    for node in root_mesh_nodes(doc):
        for p in doc['meshes'][node['mesh']]['primitives']:
            if p.get('mode', 4) != 4:
                raise ValueError('expected triangles')
            idx = read_accessor(doc, buf, p['indices']).reshape(-1, 3)
            attrs = p['attributes']
            tri.append(read_accessor(doc, buf, attrs['POSITION'])[idx])
            if semantic:
                c = read_accessor(doc, buf, attrs['COLOR_0'])[:, :3]
                if not np.issubdtype(c.dtype, np.floating):
                    if not doc['accessors'][attrs['COLOR_0']].get('normalized'):
                        raise ValueError('unscaled semantic colors')
                    c = c.astype(np.float32) / np.iinfo(c.dtype).max
                c = np.rint(np.where(c <= .0031308, c*12.92, 1.055*c**(1/2.4)-.055)*255)
                colors.append((c.astype(np.int32) @ np.array([65536,256,1], np.int32))[idx])
    return np.concatenate(tri), np.concatenate(colors) if semantic else None


def scene(tri):
    import mitsuba as mi
    if not len(tri):
        return None
    obj = mi.Mesh('surface', 3*len(tri), len(tri))
    params = mi.traverse(obj)
    params['vertex_positions'] = np.asarray(tri, np.float32).ravel()
    params['faces'] = np.arange(3*len(tri), dtype=np.uint32)
    params.update()
    return mi.load_dict({'type':'scene', 'surface':obj})


def hit(surface, start, end):
    import mitsuba as mi
    if surface is None:
        return np.zeros(len(end), dtype=bool)
    delta = end-start
    d = np.linalg.norm(delta, axis=1)
    ray = mi.Ray3f(mi.Point3f(*np.broadcast_to(start, end.shape).T), mi.Vector3f(*(delta/d[:, None]).T))
    ray.maxt = mi.Float(d)
    return np.asarray(surface.ray_test(ray)).copy()


def supported(surface, xyz):
    shift = np.array([0., 0., SUPPORT])
    return hit(surface, xyz+shift, xyz-shift)


def path_samples(path, y):
    """Use arclength intervals <= 2 cm, including each bend exactly once."""
    a = np.asarray(path, float)
    delta = np.diff(a, axis=0)
    n = np.maximum(1, np.ceil(np.linalg.norm(delta, axis=1)/STEP).astype(int))
    samples = [p + np.arange(k)[:, None]/k*v for p, v, k in zip(a, delta, n)]
    xz = np.vstack([*samples, a[-1:]])
    xyz = np.column_stack((xz[:,0], -xz[:,1], np.full(len(xz), y)))
    return xyz, np.r_[0., np.linalg.norm(np.diff(xz, axis=0), axis=1).cumsum()]


def span(flag, distance):
    starts = np.flatnonzero(np.diff(np.r_[False,flag].astype(int)) == 1)
    ends = np.flatnonzero(np.diff(np.r_[flag,False].astype(int)) == -1)
    return float(np.max(distance[ends]-distance[starts], initial=0.))


def largest_gap(xyz, missing):
    from scipy.ndimage import label
    if not missing.any():
        return 0
    p = xyz[missing,:2]
    cells = (p-p.min(0))/STEP
    if not np.allclose(cells, np.rint(cells), atol=.001, rtol=0):
        raise ValueError('expected a regular 2 cm grid')
    cells = np.rint(cells).astype(int)
    mask = np.zeros(cells.max(0)+1, dtype=bool)
    mask[tuple(cells.T)] = True
    comp, _ = label(mask)
    return int(np.bincount(comp[mask]).max())


def floor_report(r, ground, patch, suspect, blockers, common):
    from run_objectnav_ap_radio import habitat_to_glb
    grid = np.load(checked(Path(r['grid']), r['sha']), allow_pickle=False)
    if grid.shape != (r['n'], 3) or np.ptp(grid[:,1]) > 1.e-4:
        raise ValueError('unexpected floor grid')
    xyz = habitat_to_glb(grid, 0.)
    missing = ~supported(ground, xyz)
    ids = list(r['sites'])
    base = habitat_to_glb([r['sites'][j] for j in ids], 0.)
    tx = base + [0.,0.,1.6]
    ok = supported(ground, base)
    near = np.zeros(len(tx), bool)
    for dz in np.eye(3)*.05:
        near |= hit(blockers, tx-dz, tx+dz)
    sites = {j:dict(no_support=not bool(ok[i]), touches_structure=bool(near[i]),
                    selected=j in r['selected']) for i,j in enumerate(ids)}
    out = {}
    for row, route in r['paths'].items():
        a = r['picks'][row]
        points, d = path_samples(route, xyz[0,2])
        failed = ~supported(ground, points)
        longest = span(failed, d)
        rx = points+[0.,0.,.6]
        origin = tx[ids.index(a)]
        repair = hit(patch, origin, rx)
        uncertain = hit(suspect, origin, rx)
        reasons = list(common)
        if sites[a]['no_support']:
            reasons.append('ap_support')
        if sites[a]['touches_structure']:
            reasons.append('ap_surface')
        if longest >= REVIEW_SPAN-1.e-8:
            reasons.append('route_support')
        if uncertain.any():
            reasons.append('ambiguous_wall')
        out[row] = dict(ap=a, samples=len(points), unsupported=int(failed.sum()),
                        longest_m=longest, repaired=int(repair.sum()), suspect=int(uncertain.sum()),
                        exclude=reasons)
    return dict(cells=len(grid), unsupported=int(missing.sum()), largest_gap=largest_gap(xyz, missing),
                sites=sites, selected=r['selected'], tasks=out)


def run(args):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    from wifinav_wall_repair import audit
    out, building = args.out, args.scene
    records = {k:r for k,r in load(out/'input.json').items() if k.split('.')[0] == building}
    files = next(iter(records.values()))['files']
    if not all(r['files'] == files for r in records.values()):
        raise ValueError('inconsistent scene sources')
    paths = {Path(k).name[len(building)+1:]:checked(Path(k), v) for k,v in files.items()}
    v, c = mesh(paths['semantic.glb'], True)
    basis, _ = mesh(paths['basis.glb'])
    equal = np.array_equal(v,basis)
    if not np.isfinite(v).all() or not np.isfinite(basis).all():
        raise ValueError('non-finite scan')
    names = {int(r[1],16):r[2].strip().lower() for r in csv.reader(paths['semantic.txt'].read_text().splitlines()[1:])}
    mixed = np.any(c != c[:,:1], axis=1)
    rgb = c[:,0]
    codes, inverse = np.unique(rgb, return_inverse=True)
    tags = np.array([names.get(int(x), 'unknown' if x==0 else 'unmatched') for x in codes])[inverse]
    walls = (tags=='wall') & ~mixed
    unknown = (tags=='unknown') & ~mixed
    common = []
    if not equal:
        common.append('basis_semantic_mismatch')
    if mixed.any():
        common.append('mixed_semantic')
    if not walls.any() or (tags=='unmatched').mean() > .05:
        common.append('semantic_support')
    cross = np.cross(basis[:,1]-basis[:,0],basis[:,2]-basis[:,0])
    size = np.linalg.norm(cross, axis=1)
    ground = scene(basis[(size > 0) & (abs(cross[:,2]) >= .7*size)])
    if common:
        patch = suspect = np.empty((0,3,3),np.float32)
        stats = {'skipped':common}
    else:
        patch, suspect, stats = audit(v, rgb, walls, unknown)
    result = dict(scene=building, input_sha=sha(out/'input.json'), files=files, faces=len(v),
                  matching=equal, mixed=int(mixed.sum()), degenerate=int((size==0).sum()),
                  labels={t:int((tags==t).sum()) for t in ('wall','door','window','unknown','unmatched')},
                  exclude=common, patch=len(patch), suspect=len(suspect), audit=stats, floors={})
    if len(patch):
        with (out/(building+'.npz')).open('xb') as f:
            np.savez_compressed(f, wall=patch, mesh_sha=sha(paths['semantic.glb']),
                                annotation_sha=sha(paths['semantic.txt']), basis_sha=sha(paths['basis.glb']))
        result['patch_sha'] = sha(out/(building+'.npz'))
    fixed, ambiguous = scene(patch), scene(suspect)
    blockers = scene(np.concatenate([v[np.isin(tags, ['wall','door','window'])], patch]))
    for key, r in records.items():
        result['floors'][key] = floor_report(r, ground, fixed, ambiguous, blockers, common)
    save(out/(building+'.json'), result)
    print(building, len(v), common, len(patch), len(suspect), flush=True)


def summarize(args):
    out = args.out
    inp = load(out/'input.json')
    pin = sha(out/'input.json')
    totals, reasons = Counter(), Counter()
    decisions, repairs, blocks = {}, {}, {}
    for name in sorted({k.split('.')[0] for k in inp}):
        g = load(out/(name+'.json'))
        if g['input_sha'] != pin or g['scene'] != name:
            raise ValueError(name)
        totals.update(scenes=1, aligned=int(g['matching']), faces=g['faces'], mixed=g['mixed'],
                      degenerate=g['degenerate'], patched_faces=g['patch'], suspect_faces=g['suspect'],
                      scenes_patched=int(g['patch']>0), scenes_suspect=int(g['suspect']>0),
                      scenes_excluded=int(bool(g['exclude'])))
        if g['patch']:
            checked(out/(name+'.npz'), g['patch_sha'])
            repairs[name] = g['patch_sha']
        if g['exclude']:
            blocks[name] = g['exclude']
        for key, f in g['floors'].items():
            r = inp[key]
            if (key in decisions or key.split('.')[0] != name or set(f['tasks']) != set(r['paths'])
                    or set(f['sites']) != set(r['sites'])):
                raise ValueError(key)
            eligible = [a for a,s in f['sites'].items()
                        if not (g['exclude'] or s['no_support'] or s['touches_structure'])]
            kept = [i for i,t in f['tasks'].items() if not t['exclude']]
            dropped = {i:t['exclude'] for i,t in f['tasks'].items() if t['exclude']}
            decisions[key] = dict(usable_sites=eligible, kept=kept, excluded=dropped)
            totals.update(floors=1, cells=f['cells'], unsupported=f['unsupported'],
                          sites=len(f['sites']), unusable_sites=len(f['sites'])-len(eligible),
                          selected=len(f['selected']), unusable_selected=len(set(f['selected'])-set(eligible)),
                          tasks=len(f['tasks']), kept=len(kept), excluded=len(dropped),
                          floors_affected=int(bool(dropped)), floors_empty=int(not kept))
            for task in f['tasks'].values():
                reasons.update(task['exclude'])
                totals.update(repair_intersections=task['repaired'], suspect_intersections=task['suspect'],
                              routes_touching_repair=int(task['repaired']>0), route_samples=task['samples'])
    if set(inp) != set(decisions):
        raise ValueError('missing floors')
    result = dict(input_sha=pin, totals=totals, exclusions=reasons, blocked_scenes=blocks,
                  repairs=repairs, decisions=decisions)
    save(out/'quality.json', result)
    print(json.dumps([totals,reasons,blocks], ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare','run','summarize'])
    parser.add_argument('out', type=Path)
    parser.add_argument('--scene')
    parser.add_argument('--ap', type=Path, default=DEFAULT_AP)
    parser.add_argument('--grid', type=Path, default=DEFAULT_GRID)
    args = parser.parse_args()
    dict(prepare=prepare,run=run,summarize=summarize)[args.mode](args)
