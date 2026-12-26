"""Geometry-only occupancy probes. This is not a diffraction field solver."""
import argparse
import json
import os
from pathlib import Path
import time

import numpy as np


def disk(count):
    # Fibonacci spiral with a truncated Gaussian radial density (sigma=R/2).
    i = np.arange(count)
    rho = np.sqrt(-.5*np.log1p(-(i+.5)/count*(1-np.exp(-2))))
    phi = np.pi*(3-np.sqrt(5))*i
    return rho[:,None]*np.column_stack((np.cos(phi),np.sin(phi)))


def links(tx, rx, wave, offsets):
    diff = rx-tx
    dist = np.linalg.norm(diff,axis=1)
    along = diff/dist[:,None]
    a = np.cross(along,[0.,0.,1.])
    near = np.linalg.norm(a,axis=1)<1.e-7
    a[near] = np.cross(along[near],[1.,0.,0.])
    a /= np.linalg.norm(a,axis=1)[:,None]
    b = np.cross(along,a)
    shift = (offsets[:,0,None]*a+offsets[:,1,None]*b)*np.sqrt(wave*dist)[:,None]
    for t in (0.,.2,.5,.8,1.):
        yield tx+t*diff+np.sqrt(t*(1-t))*shift


def counts(scene, labels, tx, rx, wave, offsets, merge=.20):
    """Group adjacent hits on the same partition, including across segment ends.

    Adjacent surfaces within merge use the first matching semantic class
    in priority order: wall, door, window. This does not sort numeric losses.
    """
    import mitsuba as mi
    from run_rss_multiwall_pilot import component
    path = iter(links(tx,rx,wave,offsets))
    n = len(rx)
    start = next(path)
    prev = np.full(n,-np.inf)
    last = np.full(n,3)
    out = np.zeros((n,3),np.int16)
    distance = np.zeros(n)
    eps = .0001
    for seg,end in enumerate(path):
        delta = end-start
        lengths = np.linalg.norm(delta,axis=1)
        unit = delta/lengths[:,None]
        ids = np.arange(n)
        step = np.full(n,eps if seg==0 else 0.)
        for _ in range(64):
            origins = start[ids]+unit[ids]*step[:,None]
            ray = mi.Ray3f(component(origins),mi.Vector3f(*unit[ids].T))
            ray.maxt = mi.Float(lengths[ids]-step)
            detail = scene.ray_intersect(ray)
            ok = np.asarray(detail.is_valid())
            if not ok.any():
                break
            ids = ids[ok]
            step = step[ok]+np.asarray(detail.t)[ok]
            d = distance[ids]+step
            tag = labels[np.asarray(detail.prim_index)[ok]]
            same = (d-prev[ids])<=merge
            replace = same & (tag<last[ids])
            ix = ids[replace]
            out[ix,last[ix]] -= 1
            use = (~same)|replace
            ix = ids[use]
            out[ix,tag[use]] += 1
            last[ix] = tag[use]
            prev[ids] = d
            step += eps
            active = step<lengths[ids]
            ids,step = ids[active],step[active]
            if len(ids)==0:
                break
        else:
            raise ValueError("unresolved crossings")
        distance += lengths
        start = end
    if out.min()<0 or out.max()>255:
        raise ValueError("bad count")
    return out.astype(np.uint8)


def approved_overlay(directory, geometry):
    """Bind a patch to the surveyed building, never to a matching file name alone."""
    from wifinav_scene_quality import checked, load, sha
    data = load(directory/'quality.json')
    stem = geometry['source_ref'].removesuffix('.basis.glb')
    name = Path(stem).name
    record = load(directory/(name+'.json'))
    if (name in data['blocked_scenes'] or record['scene'] != name or record['exclude']
            or record['input_sha'] != data['input_sha']
            or not any(k.startswith(name+'.') for k in data['decisions'])):
        raise ValueError('scene unavailable for radio supervision')
    sources = geometry['source_sha256']
    pins = {}
    for suffix, tag in [('semantic.glb','mesh_sha'), ('semantic.txt','annotation_sha'), ('basis.glb','basis_sha')]:
        key = 'data/scene_datasets/'+stem+'.'+suffix
        if record['files'][key] != sources[key]:
            raise ValueError('geometry revision changed')
        pins[tag] = sources[key]
    if not record['patch'] and name not in data['repairs']:
        return np.empty((0,3,3), np.float32), sha(directory/'quality.json')
    file = checked(directory/(name+'.npz'), data['repairs'][name])
    with np.load(file, allow_pickle=False) as z:
        patch = z['wall']
        if (any(str(z[k]) != value for k,value in pins.items())
                or patch.shape != (record['patch'],3,3) or not np.isfinite(patch).all()):
            raise ValueError('patch metadata or coordinates changed')
    return patch, sha(directory/'quality.json')


def add_walls(surface, tags, patch):
    if not len(patch):
        return surface, tags
    import mitsuba as mi
    if len(surface.shapes()) != 1:
        raise ValueError('one structural mesh required')
    old = mi.traverse(surface.shapes()[0])
    vertices = np.asarray(old['vertex_positions']).reshape(-1,3)
    faces = np.asarray(old['faces']).reshape(-1,3)
    if len(faces) != len(tags):
        raise ValueError('inconsistent categories')
    obj = mi.Mesh('corrected', len(vertices)+3*len(patch), len(faces)+len(patch))
    target = mi.traverse(obj)
    target['vertex_positions'] = np.r_[vertices.ravel(), patch.ravel()].astype(np.float32)
    target['faces'] = np.r_[faces.ravel(), len(vertices)+np.arange(3*len(patch))].astype(np.uint32)
    target.update()
    return mi.load_dict({'type':'scene', 'walls':obj}), np.r_[tags, np.zeros(len(patch),tags.dtype)]


def run(folder, dest, turn, count, *, ap_floor_xyz=None, quality_dir=None):
    assert os.environ['CUDA_VISIBLE_DEVICES']=='' and turn in (0,1,2)
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(3)
    from audit_objectnav_ap_reproduction import StructuralRays
    from run_objectnav_ap_radio import habitat_to_glb
    from run_rss_multiwall_pilot import CATEGORIES
    assert tuple(CATEGORIES)==('wall','door','window')
    meta = json.loads((folder/'meta.json').read_text())
    cfg = meta['g']['config']
    site = np.asarray(meta['site']['xyz'] if ap_floor_xyz is None else ap_floor_xyz, dtype=float)
    if site.shape != (3,) or not np.isfinite(site).all():
        raise ValueError("AP floor position must contain three finite world coordinates")
    with np.load(folder/'fields.npz') as z:
        assert z['field']==meta['field']
        xyz = z['xyz']
    geom = StructuralRays(meta['g'])
    provenance = {}
    if quality_dir is not None:
        patch, pin = approved_overlay(quality_dir, meta['g'])
        geom.scene, geom.tags = add_walls(geom.scene, geom.tags, patch)
        provenance = dict(quality_sha=pin, patch_faces=len(patch))
        if (dest/f'screens-{turn}-{count}.npz').exists():
            raise FileExistsError('select a fresh output directory for corrected maps')
    tx = habitat_to_glb(site[None],cfg['ap_height_above_floor_m'])[0]
    rx = habitat_to_glb(xyz,cfg['rx_height_above_floor_m'])
    if turn:
        def rotate(v):
            if turn==1:
                return np.stack([-v[...,1],v[...,0],v[...,2]],axis=-1)
            a = np.deg2rad(37.)
            c,b = np.cos(a),np.sin(a)
            return (v @ np.array([[c,b,0.],[-b,c,0.],[0.,0.,1.]])).astype(v.dtype)
        tx,rx = rotate(tx),rotate(rx)
        params = mi.traverse(geom.scene.shapes()[0])
        v = rotate(np.asarray(params['vertex_positions']).reshape(-1,3))
        params['vertex_positions'] = v.ravel()
        params.update()
        geom.scene.parameters_changed()
        assert np.array_equal(np.asarray(params['vertex_positions']).reshape(-1,3),v)
    freq = 5210000000
    sample = np.vstack([np.zeros((1,2)),disk(count)])
    out = []
    start = time.monotonic()
    for i in range(0,len(sample),4):
        s = sample[i:i+4]
        batch = counts(geom.scene,geom.tags,tx,np.tile(rx,(len(s),1)),
                       299792458./freq,np.repeat(s,len(rx),axis=0))
        out.append(batch.reshape(len(s),len(rx),3))
        if i%32==0:
            print(i,round(time.monotonic()-start,2),batch.mean(axis=0))
    np.savez_compressed(dest/f'screens-{turn}-{count}.npz', xyz=xyz,tx=tx,rx=rx,
                        sample=sample,counts=np.concatenate(out),turn=turn,
                        field=meta['field'],carrier_hz=freq,ap_floor_xyz=site,**provenance)
    print('complete',len(rx),count,round(time.monotonic()-start,2))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('floor', type=Path)
    parser.add_argument('output', type=Path, help='Separate output directory for this AP position')
    parser.add_argument('turn', type=int, choices=(0, 1, 2))
    parser.add_argument('count', type=int)
    parser.add_argument('--ap-floor-xyz', type=float, nargs=3, metavar=('X', 'Y', 'Z'),
                        help='Floor anchor in Habitat coordinates, before adding AP mounting height')
    parser.add_argument('--quality-dir', type=Path, help='Verified survey and wall overlays')
    args = parser.parse_args()
    run(args.floor, args.output, args.turn, args.count, ap_floor_xyz=args.ap_floor_xyz, quality_dir=args.quality_dir)
