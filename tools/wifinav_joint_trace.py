"""Trace both routes for preselected APs. Retain de-duplicated taps, not benchmark labels."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import numpy as np

MATERIALS = (('concrete', .12), ('wood', .04), ('glass', .006))


def turn(x):
    return np.column_stack((-x[:,1], x[:,0], x[:,2]))


def world_for(q, name, scratch, frequency, rotate):
    import mitsuba as mi
    import trimesh
    from sionna.rt import ITURadioMaterial, PlanarArray, Scene
    from run_objectnav_ap_radio import semantic_geometry
    from wifinav_scene_quality import checked, load
    from wifinav_screen_probes import approved_overlay, add_walls
    files = load(q/(name+'.json'))['files']
    src = next(k for k in files if k.endswith('.basis.glb'))
    patch, pin = approved_overlay(q, dict(source_ref=src.removeprefix('data/scene_datasets/'),
                                         source_sha256=files))
    paths = {k:checked(Path(k), v) for k,v in files.items()}
    stem = src.removesuffix('.basis.glb')
    raw, labels, _ = semantic_geometry(paths[stem+'.semantic.glb'], paths[stem+'.semantic.txt'])
    scene, tags = add_walls(raw, labels, patch)
    params = mi.traverse(scene.shapes()[0])
    v = np.asarray(params['vertex_positions']).reshape(-1,3)
    faces = np.asarray(params['faces']).reshape(-1,3)
    if len(tags)!=len(faces) or not np.isin(tags,[0,1,2]).all():
        raise ValueError('semantic assignments')
    body = {'type':'scene'}
    for i,(kind, thickness) in enumerate(MATERIALS):
        f = faces[tags==i]
        if len(f):
            pts, inv = np.unique(v[f.flatten()],axis=0,return_inverse=True)
            if rotate:
                pts = turn(pts)
            mesh = scratch/(kind+'.ply')
            trimesh.Trimesh(vertices=pts, faces=inv.reshape(-1,3), process=False).export(mesh)
            mat = ITURadioMaterial(name='mat-'+kind, itu_type=kind, thickness=thickness)
            body['surface-'+kind] = {'type':'ply', 'filename':str(mesh), 'mat-'+kind:mat}
    world = Scene(mi_scene=mi.load_dict(body))
    if len(world.radio_materials)!=len(set(tags)):
        raise ValueError('material count')
    world.frequency = frequency
    world.tx_array = world.rx_array = PlanarArray(num_rows=1,num_cols=1,pattern='iso',polarization='V')
    if abs(float(np.asarray(world.frequency).item())-frequency)>512:
        raise ValueError('frequency')
    return world, pin, np.bincount(tags,minlength=3)


def taps(raw):
    from objectnav_receiver_v2 import unique_rays
    if not raw:
        return []
    seq = np.zeros((32,len(raw)),int)
    xyz = np.zeros((32,len(raw),3))
    for i,(s,h,*_) in enumerate(raw):
        if s:
            seq[:len(s),i], xyz[:len(s),i] = s,h
    keep = unique_rays(seq,xyz,np.array([r[2] for r in raw]),np.array([r[6] for r in raw]))
    return [(a.real,a.imag,t,h,p) for (_,_,t,a,h,p,_),use in zip(raw,keep) if use and abs(a)>0]


def batch(world, rx, args, log):
    from sionna.rt import Receiver, PathSolver
    from wifinav_radio_fast import WIDE, Saturated
    from wifinav_ray_union import extract
    solver = PathSolver(deterministic=True)
    if args.repair:
        from wifinav_val_complete import transmitted
        solver._candidate_generator = transmitted
    check = solver._image_method
    def guard(*a,**kw):
        if kw['paths'].buffer_size>=WIDE:
            raise Saturated
        return check(*a,**kw)
    solver._image_method = guard
    for i,p in enumerate(rx):
        world.add(Receiver(name=f'rx-{i}',position=p.tolist()))
    try:
        paths = solver(world,max_depth=32 if args.repair else 12,max_num_paths_per_src=WIDE,
                       samples_per_src=args.rays,los=True,specular_reflection=True,
                       diffuse_reflection=False,refraction=True,seed=args.seed,
                       diffraction=not args.repair,edge_diffraction=False)
        rows = extract(paths,len(rx))
        log.append(len(rx))
        return [taps(r) for r in rows]
    except Saturated:
        if len(rx)==1:
            raise
    finally:
        for i in range(len(rx)):
            world.remove(f'rx-{i}')
    return [r for part in np.array_split(rx,2) for r in batch(world,part,args,log)]


def trace(args, file):
    from sionna.rt import Transmitter
    from run_objectnav_ap_radio import habitat_to_glb
    from wifinav_ax210 import profile
    start = time.monotonic()
    out = args.out/file.name
    with np.load(file) as z:
        tx, rx = [habitat_to_glb(z[k],0.) for k in ('tx','rx')]
        powers = z['powers']
    if args.rotate:
        tx,rx = turn(tx),turn(rx)
    sig = hashlib.sha256(file.read_bytes()).hexdigest()
    if out.exists():
        with np.load(out) as z:
            if z['source']!=sig or z['seed']!=args.seed or z['rays']!=args.rays or bool(z.get('rotate',False))!=args.rotate:
                raise ValueError('incompatible cache')
        return
    reuse = None
    if args.repair:
        with np.load(args.repair/file.name) as z:
            if (z['source']!=sig or z['seed']!=args.seed or z['rays']!=args.rays
                    or bool(z.get('rotate',False))!=args.rotate):
                raise ValueError('unmatched input for direct-path repair')
            offsets, old, oldpin = z['offsets'], z['taps'], str(z['quality'])
            reuse = [old[a:b] for a,b in zip(offsets,offsets[1:])]
    print('begin',file.stem,len(tx),len(rx),flush=True)
    with tempfile.TemporaryDirectory(dir=args.out) as scratch:
        world,pin,faces = world_for(args.q,file.stem.split('.')[0],Path(scratch),profile()['center_hz'],args.rotate)
        trace_start = time.monotonic()
        log, data, ptr = [], [], [0]
        empty = []
        if reuse is not None and (len(reuse)!=len(rx)*len(tx) or oldpin!=pin):
            raise ValueError('mismatched original geometry')
        for j,point in enumerate(tx):
            rows = reuse[j*len(rx):(j+1)*len(rx)] if reuse is not None else [[] for _ in rx]
            todo = [i for i,r in enumerate(rows) if not len(r)]
            empty.extend([not len(r) for r in rows])
            world.add(Transmitter(name='tx',position=point.tolist(),power_dbm=float(powers[j])))
            for a in range(0,len(todo),args.batch):
                take = todo[a:a+args.batch]
                found = batch(world,rx[take],args,log)
                if len(found)!=len(take):
                    raise ValueError('short receiver batch')
                for i,r in zip(take,found):
                    rows[i]=r
                if a%(args.batch*10)==0:
                    print('progress',file.stem,j,a,sum(map(len,rows)),round(time.monotonic()-start,2),flush=True)
            for r in rows:
                data.extend(r)
                ptr.append(len(data))
            world.remove('tx')
    end = time.monotonic()
    rays = np.array(data,float).reshape(-1,5)
    if len(ptr)!=len(tx)*len(rx)+1 or not np.isfinite(rays).all():
        raise ValueError('incomplete taps')
    temp = out.with_suffix('.partial')
    with temp.open('wb') as f:
        np.savez(f, offsets=ptr,taps=rays,source=sig,quality=pin,faces=faces,rays=args.rays,seed=args.seed,
                 rotate=args.rotate,through=np.array(empty) & bool(args.repair),batch=args.batch,
                 elapsed=end-start,trace_s=end-trace_start,batches=log,carrier=profile()['center_hz'])
    os.replace(temp,out)
    print('complete',file.stem,len(ptr)-1,len(data),int((np.diff(ptr)==0).sum()),round(end-start,2),flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ['q','inputs','out']:
        p.add_argument(k,type=Path)
    p.add_argument('--batch',type=int,default=16,choices=range(1,17))
    p.add_argument('--seed',type=int,default=86)
    p.add_argument('--rays',type=int,default=200000)
    p.add_argument('--part',type=int,default=0)
    p.add_argument('--parts',type=int,default=1)
    p.add_argument('--rotate',action='store_true')
    p.add_argument('--repair',type=Path)
    args = p.parse_args()
    import mitsuba as mi
    mi.set_variant(os.environ['WIFINAV_RAY_VARIANT'])
    from wifinav_radio_fast import initialize
    initialize()
    args.out.mkdir(exist_ok=True,parents=True)
    files=sorted(args.inputs.glob('*.npz'))
    if not files or not 0<=args.part<args.parts:
        raise ValueError('empty inputs or invalid partition')
    for file in files[args.part::args.parts]:
        trace(args,file)


if __name__=='__main__':
    main()
