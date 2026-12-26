"""Optional, deterministic floor echo for the ten-task CSI pilot.

The base solver contains walls, doors and windows only. Approximate each
surveyed floor by a horizontal plane. Require local scan support and two
clear legs in the patched structural mesh. No antenna/label fitting.
"""
import argparse
import json
import os
from pathlib import Path

import numpy as np

from wifinav_cone_probe import C, Face, dot, unit, vertical

PILOT = '4f701d419218838be17e95bdc536fae168e7d9c695823976c7274b6113db778b'
FC = 5_210_000_000
HEIGHT_BAND = .15
SUPPORT = .03
MIN_NZ = .95


def level(triangles, expected):
    """Use triangle area weights so scan sampling density cannot set height."""
    t = np.asarray(triangles, float)
    n = np.cross(t[:, 1]-t[:, 0], t[:, 2]-t[:, 0])
    w = np.linalg.norm(n, axis=1)
    z = t[:, :, 2].mean(axis=1)
    ok = (w > 0) & (abs(n[:, 2]) >= w*MIN_NZ) & (abs(z-expected) <= HEIGHT_BAND)
    if not ok.any():
        raise ValueError('no horizontal floor support in this storey')
    ix = np.flatnonzero(ok)[np.argsort(z[ok])]
    return float(z[ix[np.searchsorted(w[ix].cumsum(), w[ix].sum()/2)]])


def echo(tx, rx, height):
    """GLB coordinates, vertical polarization. Carrier phase is applied downstream."""
    if (tx.shape != rx.shape or tx.ndim != 2 or tx.shape[1] != 3
            or not np.isfinite([tx, rx]).all() or not np.isfinite(height)
            or np.any(tx[:, 2] <= height) or np.any(rx[:, 2] <= height)):
        raise ValueError('both endpoints must be above the floor')
    ht, hr = tx[:, 2]-height, rx[:, 2]-height
    p = tx + (rx-tx)*(ht/(ht+hr))[:, None]
    p[:, 2] = height
    ki, ko = unit(p-tx), unit(rx-p)
    distance = np.linalg.norm(p-tx, axis=1) + np.linalg.norm(rx-p, axis=1)
    # Same concrete proxy as the structural material. The Face provides
    # only the normal and dielectric response, not a footprint.
    face = Face(dict(xyz=[[0,0,0], [1,0,0], [1,1,0], [0,1,0]],
                     eps_r=5.24, sigma=.0462*(FC/1e9)**.7822, thickness=.12), FC)
    gain = dot(face.reflect(vertical(ki), ki, ko), vertical(ko))*C/(4*np.pi*FC*distance)
    arrival = -ko
    taps = np.column_stack((gain.real, gain.imag, distance/C,
                            np.arccos(np.clip(arrival[:, 2], -1, 1)),
                            np.arctan2(arrival[:, 1], arrival[:, 0])))
    return p, taps


def mesh(triangles):
    import mitsuba as mi
    obj = mi.Mesh('surface', len(triangles)*3, len(triangles))
    params = mi.traverse(obj)
    params['vertex_positions'] = triangles.ravel().astype(np.float32)
    params['faces'] = np.arange(len(triangles)*3, dtype=np.uint32)
    params.update()
    return mi.load_dict({'type': 'scene', 'surface': obj})


def surfaces(quality, scene):
    from wifinav_scene_quality import checked, load
    from wifinav_screen_probes import approved_overlay
    import mitsuba as mi
    import run_objectnav_ap_radio as radio
    files = load(quality/(scene+'.json'))['files']
    src = next(k for k in files if k.endswith('.basis.glb'))
    patch, pin = approved_overlay(quality, dict(source_ref=src.removeprefix('data/scene_datasets/'),
                                               source_sha256=files))
    paths = {k: checked(Path(k), v) for k, v in files.items()}
    stem = src.removesuffix('.basis.glb')
    # Single-process CLI. Reuse the exact majority-label and validation rules.
    original = radio.CATEGORIES
    if tuple(original) != ('wall', 'door', 'window'):
        raise ValueError('changed structural categories')
    try:
        radio.CATEGORIES = (*original, 'floor')
        raw, tags, _ = radio.semantic_geometry(paths[stem+'.semantic.glb'], paths[stem+'.semantic.txt'])
    finally:
        radio.CATEGORIES = original
    params = mi.traverse(raw.shapes()[0])
    verts = np.asarray(params['vertex_positions']).reshape(-1, 3)
    faces = np.asarray(params['faces']).reshape(-1, 3)
    floor = verts[faces[tags == 3]]
    walls = np.concatenate((verts[faces[tags < 3]], patch), axis=0)
    return floor, walls, pin


def clear(scene, a, b):
    import mitsuba as mi
    d = unit(b-a)
    ray = mi.Ray3f(mi.Point3f(*(a+.0001*d).T), mi.Vector3f(*d.T))
    ray.maxt = mi.Float(np.linalg.norm(b-a, axis=1)-.0002)
    return ~np.asarray(scene.ray_test(ray))


def supported(floor, points):
    import mitsuba as mi
    rays = mi.Ray3f(mi.Point3f(*(points+[0,0,SUPPORT]).T), mi.Vector3f(0,0,-1))
    rays.maxt = 2*SUPPORT
    si = floor.ray_intersect(rays)
    return (np.asarray(si.is_valid()) & (abs(np.asarray(si.n.z)) >= MIN_NZ)
            & (abs(np.asarray(si.p.z)-points[:, 2]) <= SUPPORT))


def process(item, inputs, quality, out):
    from run_objectnav_ap_radio import habitat_to_glb
    from wifinav_scene_quality import checked, sha
    name = item['task'].split(':')[0]
    file = inputs/(name+'.npz')
    with np.load(checked(file, item['sha256'])) as z:
        if z['task'] != item['task']:
            raise ValueError('task mismatch')
        a, b = [habitat_to_glb(z[k], 0) for k in ('tx', 'rx')]
    tx, rx = np.repeat(a, len(b), axis=0), np.tile(b, (len(a), 1))
    if len(tx) != item['links']:
        raise ValueError('link count mismatch')
    floor, walls, pin = surfaces(quality, name.split('.')[0])
    expected = np.median(b[:, 2])-.60
    h = level(floor, expected)
    p, taps = echo(tx, rx, h)
    support = supported(mesh(floor), p)
    objects = mesh(walls)
    visible = clear(objects, tx, p) & clear(objects, rx, p)
    valid = support & visible & (np.linalg.norm(taps[:, :2], axis=1) > 0)
    taps[~valid] = 0
    dest = out/file.name
    with dest.open('xb') as f:
        np.savez_compressed(f, source=item['sha256'], quality=pin, taps=taps, valid=valid,
                            floor_z=h, carrier=FC, support=support, visible=visible)
    return dict(task=item['task'], n=len(valid), valid=int(valid.sum()), supported=int(support.sum()),
                clear=int(visible.sum()), height_m=h, delta_m=float(h-expected),
                quality=pin, sha256=sha(dest))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for k in ('joint', 'quality', 'out'):
        cli.add_argument(k, type=Path)
    args = cli.parse_args()
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or os.environ.get('WIFINAV_RAY_VARIANT') != 'llvm_ad_mono_polarized':
        raise ValueError('requires CPU variant and hidden GPUs')
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(3)
    from wifinav_scene_quality import checked
    inputs = args.joint/'inputs'
    src = json.loads(checked(inputs/'manifest.json', PILOT).read_bytes())
    rows = []
    for item in src['pilot']:
        rows.append(process(item, inputs, args.quality, args.out))
        print(rows[-1], flush=True)
    if len(rows) != 10 or sum(r['n'] for r in rows) != 7205:
        raise ValueError('incomplete pilot')
    with (args.out/'floor.json').open('x') as fp:
        json.dump(dict(pilot=PILOT, rows=rows), fp, indent=2, allow_nan=False)
