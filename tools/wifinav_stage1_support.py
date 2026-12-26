"""Check support beneath exact antenna samples independently of the nearest grid.

CPU only. Preserve the frozen field and the samples. Each NPZ key is the task
ID and its [N] boolean vector refers to the original sample order.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

import numpy as np

from wifinav_scene_quality import SUPPORT, checked, load, mesh, scene, sha, supported

MASK = 'f19ae4f96e0b6a0c708be34e1f3e835051f78f42e6a715ed409459cdbcf8d48b'


def split_surfaces(tri):
    normal = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    size = np.linalg.norm(normal, axis=1)
    flat = np.abs(normal[:, 2]) >= .7 * size
    return tri[(size > 0) & flat], tri[(size > 0) & ~flat]


def ground_points(rx, height):
    # Habitat (X,Y,Z) -> GLB (X,-Z,Y) with the receiver height removed.
    if rx.ndim != 2 or rx.shape[1] != 3 or not np.isfinite(rx).all():
        raise ValueError('invalid coordinates')
    return np.column_stack((rx[:, 0], -rx[:, 2], rx[:, 1]-height))


def summarize(grid, exact, step, antennas):
    if (grid.dtype != bool or exact.dtype != bool or grid.shape != exact.shape
            or grid.ndim != 1 or not grid.size or step.shape != grid.shape
            or not np.isfinite(step).all() or np.any(step <= 0)):
        raise ValueError('invalid masks or arc intervals')
    boundaries = np.diff(np.r_[False, ~exact, False].astype(int))
    runs = zip(np.flatnonzero(boundaries == 1), np.flatnonzero(boundaries == -1))
    longest = max((float(step[a:b].sum()) for a, b in runs), default=0.)
    counts = Counter(samples=len(grid), links=len(grid)*antennas)
    for name, mask in [('grid_only_missing', ~grid & exact), ('exact_only_missing', grid & ~exact),
                       ('both_missing', ~grid & ~exact), ('both_valid', grid & exact),
                       ('exact_missing', ~exact), ('either_missing', ~grid | ~exact)]:
        counts[name] = int(mask.sum())
        counts[name+'_links'] = counts[name]*antennas
        counts[name+'_tasks'] = int(mask.any())
    return counts, longest


def main(q, assets, out):
    return run_cohort(q, assets, out, MASK, 944)


def run_cohort(q, assets, out, expected_mask, expected_tasks):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)

    if out.suffix != '.npz' or out.exists() or out.with_suffix('.json').exists():
        raise ValueError('supply an unused .npz path')
    source = assets/'manifest.json'
    source_sha = sha(source)
    manifest = load(source)
    if (manifest['schema'] != 'wifinav.stage1.v1' or manifest['source']['mask_sha'] != expected_mask
            or manifest['rx_height_m'] != .6):
        raise ValueError('unrecognized stage-one asset schema')
    mask = load(checked(q/'valid_cells.json', expected_mask))
    quality = load(checked(q/'quality.json', mask['quality_sha']))
    inputs = load(checked(q/'input.json', quality['input_sha']))
    groups = defaultdict(list)
    for t in manifest['tasks']:
        groups[t['floor'].split('.')[0]].append(t)
    result = {}
    total = Counter()
    max_gap = 0.
    for name, rows in sorted(groups.items()):
        files = inputs[rows[0]['floor']]['files']
        path = next(k for k in files if k.endswith('.basis.glb'))
        tri, _ = mesh(checked(Path(path), files[path]))
        horizontal, steep = split_surfaces(tri)
        ground = scene(horizontal)
        flagged = []
        for t in rows:
            with np.load(checked(assets/t['file'], t['sha256']), allow_pickle=False) as z:
                key = t['task']
                if (key in result or str(z['task']) != key or key.split(':')[0] != t['floor']
                        or len(z['rx']) != t['samples'] or len(z['powers']) != len(t['sites'])):
                    raise ValueError(f'inconsistent sample metadata: {key}')
                xyz = ground_points(z['rx'], manifest['rx_height_m'])
                exact = supported(ground, xyz)
                counts, gap = summarize(z['valid'], exact, z['step'], len(t['sites']))
                total.update(counts)
                max_gap = max(max_gap, gap)
                result[key] = exact
                if not exact.all():
                    flagged.append(xyz[~exact])
        if flagged:
            # Diagnose locally steep surfaces without accepting them as ground.
            total['missing_with_steep_hit'] += int(supported(scene(steep), np.vstack(flagged)).sum())
        print(name, len(rows), flush=True)
    if (len(result) != expected_tasks or any(total[k] != manifest['total'][k] for k in ('samples', 'links'))
            or sha(source) != source_sha):
        raise ValueError('different task cohort or changing inputs')
    with out.open('xb') as f:
        np.savez_compressed(f, **result)
    with np.load(out, allow_pickle=False) as z:
        if set(z.files) != set(result) or any(not np.array_equal(z[k], v) for k, v in result.items()):
            raise ValueError('support replay failed')
    report = dict(tasks=len(result), manifest_sha=source_sha, support_sha=sha(out),
                  script_sha=sha(Path(__file__)), grid_mask_sha=expected_mask, half_range_m=SUPPORT,
                  min_abs_normal_z=.7, longest_missing_m=max_gap, counts=total)
    with out.with_suffix('.json').open('x') as f:
        json.dump(report, f, indent=2, allow_nan=False)
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('q', 'assets', 'out'):
        parser.add_argument(arg, type=Path)
    main(**vars(parser.parse_args()))
