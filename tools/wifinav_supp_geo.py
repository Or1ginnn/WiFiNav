"""Build the train supplement's 2 cm radio grids and screened AP pools.

Run grid under Habitat, then audit under the CPU Mitsuba environment. All
paths are relative to the WiFiNav root. The source package stays read-only.
"""
import argparse
import csv
import hashlib
import math
from pathlib import Path

import numpy as np

from wifinav_scene_quality import load, save


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def grid(train, out, floors):
    from wifinav_grid2 import coordinates, checked, PINS, STEP

    folder, pin = PINS['train']
    manifest = train/folder/'manifest.json'
    source = load(checked(manifest, pin))
    if source['split'] != 'train' or STEP != .02 or not floors or len(floors) != len(set(floors)):
        raise ValueError('expected unique train floors and 2 cm grid')
    scenes = {s['scene']: s for s in source['scenes']}
    target = out/'grids'
    target.mkdir(parents=True)
    records = {}
    for key in sorted(floors):
        name, fid = key.split('.')
        rec = scenes[name]
        if (rec['partition'] != 'train' or rec['signal_label_exclusion']
                or name in source['signal_label_exclusions']):
            raise ValueError(f'not an eligible training scene: {name}')
        fname = f"{source['radio_dir']}/{name}.geometry.json"
        pool = name+'.pool.json'
        geo = load(checked(train/fname, rec['files'][fname]))
        checked(train/pool, rec['files'][pool])
        cfg = geo['config']
        if (geo['split'] != 'train' or geo['source_ref'] != rec['source_ref']
                or Path(geo['source_ref']).parts[1] != 'train'
                or cfg['ap_height_above_floor_m'] != 1.6 or cfg['rx_height_above_floor_m'] != .6
                or cfg['floor_tolerance_m'] != .28
                or any(abs(geo['settings'][k]-.05) > 1e-7 for k in ('cell_size', 'cell_height'))
                or Path(geo['navmesh']).resolve() != (train/(name+'.navmesh')).resolve()):
            raise ValueError(f'changed train geometry or heights: {key}')
        meta = dict(geometry=str(train/fname), sha=rec['files'][fname], y=geo['floors'][fid]['y'])
        points = coordinates(meta)
        path = target/(key+'.npy')
        with path.open('xb') as f:
            np.save(f, points)
        print(key, len(points), flush=True)
        records[key] = dict(**meta, pool=str(train/pool), pool_sha=rec['files'][pool],
                            grid=str(path), grid_sha=digest(path), n=len(points))
    save(target/'grid.json', dict(manifest=str(manifest), manifest_sha=pin, step=STEP,
                                  floors=records))


def screen(points, original, ground, vertical, clearance, roof, distance, y):
    """Apply AP47's six placement checks, minimum anchor distance and deduplication."""
    from wifinav_task_ap_assignment import location

    xyz = np.asarray(points, float)
    if (xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all()
            or not 1 <= original <= len(xyz)):
        raise ValueError('invalid candidate pool')
    checks = dict(ground=ground, vertical=vertical, space=clearance, overhead=roof,
                  on_map=distance <= .03, level=abs(xyz[:, 1]-y) <= .28)
    sites, rejected, seen = {}, {}, set()
    for i, p in enumerate(xyz):
        rank = str(i+1)
        errors = [k for k, v in checks.items() if not v[i]]
        if i+1 != original and math.dist(p[::2], xyz[original-1, ::2]) < 1.3:
            errors.append('near_anchor')
        if location(p) in seen:
            errors.append('duplicate')
        if errors:
            rejected[rank] = errors
        else:
            seen.add(location(p))
            sites[rank] = p.tolist()
    if not sites:
        raise ValueError('no acceptable AP site')
    return sites, rejected


def floor_input(key, record, paths):
    from scipy.spatial import cKDTree
    from run_objectnav_ap_radio import physical_mesh
    from wifinav_ap_preview import check_mesh
    from wifinav_scene_quality import checked

    _, fid = key.split('.')
    geo = load(checked(Path(record['geometry']), record['sha']))
    pool = load(checked(Path(record['pool']), record['pool_sha']))
    files = {k: v for k, v in geo['source_sha256'].items()
             if k.startswith('data/scene_datasets/') or k == geo['navmesh']}
    for k, v in files.items():
        checked(Path(k), v)
    points = np.asarray([p['xyz'] for p in pool['floors'][fid]['candidates']], float)
    audit = geo['ap_floor_validation'][fid]
    original = audit['chosen_rank']
    prior, = geo['floors'][fid]['candidates']
    if (not 1 <= original <= len(points) or len(points) != audit['candidate_count']
            or prior['xyz'] != points[original-1].tolist()):
        raise ValueError(f'AP rank changed: {key}')
    grid_points = np.load(checked(Path(record['grid']), record['grid_sha']))
    if (grid_points.shape != (record['n'], 3) or not np.isfinite(grid_points).all()
            or not np.all(grid_points[:, 1] == record['y'])):
        raise ValueError(f'invalid grid: {key}')
    available = {str(t['source_row']): t['native'] for t in geo['tasks'] if t['floor'] == fid}
    if (not paths or not set(paths) <= available.keys()
            or any(not np.array_equal(available[i], path) for i, path in paths.items())):
        raise ValueError(f'unexpected task rows: {key}')
    mesh = physical_mesh(Path('data/scene_datasets')/geo['source_ref'])[0]
    checks = check_mesh(mesh, points)
    if int(checks[0].sum()) != audit['matched']:
        raise ValueError(f'ground probes disagree: {key}')
    distance, _ = cKDTree(grid_points[:, ::2]).query(points[:, ::2])
    sites, rejected = screen(points, original, *checks, distance, record['y'])
    anchor = str(original)
    if anchor not in sites:
        raise ValueError(f'original anchor {key}/{anchor} failed: {rejected[anchor]}')
    # The historical route audit uses the original anchor as a geometry probe.
    # Final per-task radio assignments are frozen separately.
    return dict(grid=record['grid'], sha=record['grid_sha'], n=record['n'], files=files,
                sites=sites, anchor=anchor, selected=[anchor],
                paths={i: path[:, ::2].tolist() for i, path in paths.items()},
                picks={i: anchor for i in paths}, geometry=record['geometry'],
                geometry_sha=record['sha'], pool=record['pool'], pool_sha=record['pool_sha'],
                pool_size=len(points), rejected=rejected)


def arrays(record, decision, grid_points, valid):
    sites = sorted(decision['usable_sites'], key=int)
    if (record['anchor'] not in sites or len(sites) != len(set(sites))
            or not set(sites) <= record['sites'].keys()
            or not np.isfinite(grid_points).all() or grid_points.shape != (record['n'], 3)
            or valid.dtype != bool or valid.shape != (record['n'],) or not valid.any()):
        raise ValueError('invalid AP list, grid, or support mask')
    tx = np.asarray([record['sites'][s] for s in sites], float)
    if tx.shape != (len(sites), 3) or not np.isfinite(tx).all():
        raise ValueError('invalid AP coordinates')
    return dict(xyz=grid_points+[0., .6, 0.], valid=valid, tx=tx+[0., 1.6, 0.],
                sites=np.asarray(sites), anchor=np.asarray(record['anchor']))


def review_surface(record):
    """Reconstruct only unresolved faces, which are absent from the patch archive."""
    from wifinav_scene_quality import checked, mesh, scene
    from wifinav_wall_repair import audit

    if not record['suspect']:
        return None
    files = record['files']
    model = next(f for f in files if f.endswith('.semantic.glb'))
    annotation = str(Path(model).with_suffix('.txt'))
    tri, colors = mesh(checked(Path(model), files[model]), True)
    lines = checked(Path(annotation), files[annotation]).read_text().splitlines()[1:]
    names = {int(r[1], 16): r[2].strip().lower() for r in csv.reader(lines)}
    rgb = colors[:, 0]
    codes, ix = np.unique(rgb, return_inverse=True)
    tags = np.array([names.get(int(c), 'unknown' if c == 0 else 'unmatched') for c in codes])[ix]
    _, suspect, _ = audit(tri, rgb, tags == 'wall', tags == 'unknown')
    if (colors != colors[:, :1]).any() or len(suspect) != record['suspect']:
        raise ValueError('unresolved face replay differs')
    return scene(suspect)


def review_links(surface, tx, paths):
    """Check every eligible AP to the selected 3D route midpoints on this floor."""
    from wifinav_scene_quality import hit
    from wifinav_joint_inputs import sample
    from run_objectnav_ap_radio import habitat_to_glb

    if surface is None:
        return dict(rays=0, intersections=0)
    rx = np.vstack([sample(path, 0)['rx'] for path in paths.values()])
    ends = habitat_to_glb(rx, 0.)
    n = sum(int(hit(surface, start, ends).sum()) for start in habitat_to_glb(tx, 0.))
    return dict(rays=len(rx)*len(tx), intersections=n)


def publish(out, paths):
    from wifinav_quality_mask import valid_cells
    from wifinav_scene_quality import checked
    from wifinav_screen_probes import approved_overlay

    q = out/'quality'
    target = out/'geo'
    target.mkdir()
    quality = load(q/'quality.json')
    records = load(checked(q/'input.json', quality['input_sha']))
    gridinfo = load(out/'grids/grid.json')
    if (quality['blocked_scenes'] or set(quality['decisions']) != set(records)
            or set(gridinfo['floors']) != set(records)):
        raise ValueError('quarantined or missing geometry')
    source = dict(manifest=gridinfo['manifest'], manifest_sha=gridinfo['manifest_sha'],
                  selection_sha=digest(out/'selection.json'),
                  grid_manifest_sha=digest(out/'grids/grid.json'), input_sha=quality['input_sha'],
                  quality_sha=digest(q/'quality.json'), mask_sha=digest(q/'valid_cells.json'),
                  script_sha=digest(Path(__file__)))
    report = dict(source=source, navmesh_m=.05, grid_m=.02, rx_height_m=.6, ap_height_m=1.6,
                  partition='train', floors={})
    review = {}
    for key, rec in records.items():
        decision = quality['decisions'][key]
        name = key.split('.')[0]
        if name not in review:
            review[name] = review_surface(load(q/(name+'.json')))
        geo = load(checked(Path(rec['geometry']), rec['geometry_sha']))
        patch, pin = approved_overlay(q, geo)
        if pin != source['quality_sha'] or decision['excluded'] or set(decision['kept']) != set(rec['paths']):
            raise ValueError(f'incomplete audit: {key} {decision["excluded"]}')
        gridfile = checked(Path(rec['grid']), rec['sha'])
        valid = valid_cells(q, key, gridfile)
        data = arrays(rec, decision, np.load(gridfile), valid)
        links = review_links(review[name], data['tx'], paths[key])
        if links['intersections']:
            raise ValueError(f'potential AP links cross unresolved geometry: {key} {links}')
        path = target/(key+'.npz')
        with path.open('xb') as f:
            np.savez(f, **data)
        with np.load(path, allow_pickle=False) as z:
            if set(z.files) != set(data) or any(not np.array_equal(z[k], a) for k, a in data.items()):
                raise ValueError(f'failed replay: {key}')
        row = dict(sha256=digest(path), file=str(path), grid_sha=rec['sha'], anchor=rec['anchor'],
                   pool_size=rec['pool_size'], screened=len(rec['sites']), usable=len(data['sites']),
                   tasks=len(decision['kept']), cells=len(valid), valid_cells=int(valid.sum()),
                   wall_patches=len(patch), unresolved_face_check=links)
        report['floors'][key] = row
        print(key, row, flush=True)
    save(target/'manifest.json', report)


def routes(tasks, floors):
    paths = {k: {} for k in floors}
    for task in tasks:
        key, i = task['floor'], str(task['row'])
        path = np.asarray(task['native'], float)
        if (key not in paths or i in paths[key] or task['task'] != key+':'+i
                or task['scene'] != key.split('.')[0] or path.ndim != 2
                or path.shape[1] != 3 or len(path) < 2 or not np.isfinite(path).all()):
            raise ValueError('invalid or duplicate training task')
        paths[key][i] = path
    if not all(paths.values()):
        raise ValueError('floor without selected tasks')
    return paths


def audit(out):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    import wifinav_scene_quality as survey
    from wifinav_quality_mask import build

    q = out/'quality'
    info = load(out/'grids/grid.json')
    survey.checked(Path(info['manifest']), info['manifest_sha'])
    paths = routes(load(out/'selection.json')['tasks'], info['floors'])
    records = {k: floor_input(k, r, paths[k]) for k, r in info['floors'].items()}
    q.mkdir()
    save(q/'input.json', records)
    for name in sorted({k.split('.')[0] for k in records}):
        survey.run(argparse.Namespace(out=q, scene=name))
    survey.summarize(argparse.Namespace(out=q))
    build(q)
    publish(out, paths)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('grid')
    p.add_argument('train', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('floors', nargs='+')
    commands.add_parser('audit').add_argument('out', type=Path)
    args = parser.parse_args()
    if args.command == 'grid':
        grid(args.train, args.out, args.floors)
    else:
        audit(args.out)
