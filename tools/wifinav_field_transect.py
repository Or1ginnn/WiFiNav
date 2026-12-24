"""Trace a power jump, an indoor fan-shaped pattern or a rigid rotation control."""
from pathlib import Path
import os
import sys
import json
import numpy as np


def quarter_turn(points):
    """Rotate GLB X,Y around vertical Z by +90 degrees without interpolation."""
    a = np.asarray(points)
    return np.stack((-a[...,1],a[...,0],a[...,2]),axis=-1)


def welded_world(structure, scratch, thickness, rotate=0):
    """Diagnostic only: exact-coordinate welding, same faces and face order, no filling."""
    import mitsuba as mi
    import trimesh
    from sionna.rt import ITURadioMaterial, PlanarArray, Scene
    from wifinav_channel import FREQUENCY
    params = mi.traverse(structure.scene.shapes()[0])
    vertices = np.asarray(params['vertex_positions']).reshape(-1,3)
    faces = np.asarray(params['faces']).reshape(-1,3)
    xyz,inv = np.unique(vertices,axis=0,return_inverse=True)
    welded = inv.reshape(-1)[faces]
    assert np.array_equal(xyz[welded],vertices[faces])
    if rotate:
        xyz,vertices = quarter_turn(xyz),quarter_turn(vertices)
    mesh = scratch/'welded.ply'
    trimesh.Trimesh(vertices=xyz,faces=welded,process=False).export(mesh)
    material = ITURadioMaterial(name='generic-wall',itu_type='concrete',thickness=thickness/1000.)
    world = Scene(mi_scene=mi.load_dict({'type':'scene','structure':{'type':'ply','filename':str(mesh),
                                                                       'bsdf':material}}))
    p = mi.traverse(world.mi_scene.shapes()[0])
    x = np.asarray(p['vertex_positions']).reshape(-1,3)
    f = np.asarray(p['faces']).reshape(-1,3)
    assert len(x)==len(xyz) and np.array_equal(x[f],vertices[faces])
    world.frequency = FREQUENCY
    world.tx_array = world.rx_array = PlanarArray(num_rows=1,num_cols=1,pattern='iso',polarization='V')
    return world


def run(folder, dest, budget, thickness, diffraction, part=0, total=0, weld=0, whole=0, rotate=0, probe=0, *, nic=None):
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    from wifinav_radio_fast import initialize, WIDE, Saturated
    from wifinav_ray_union import extract, power
    from audit_objectnav_ap_receiver import make_scene
    from run_objectnav_ap_radio import habitat_to_glb
    from sionna.rt import Transmitter, Receiver, PathSolver
    from wifinav_channel import MODEL, TX_DBM
    initialize()
    dr.set_thread_count(3)
    meta = json.loads((folder/'meta.json').read_text())
    g = meta['g']
    with np.load(folder/'fields.npz') as z:
        assert z['field']==meta['field'] and z['model']==MODEL
        xyz,db = z['xyz'], z['new']
    ij = np.rint((xyz[:,::2]-xyz[:,::2].min(0))/.02).astype(int)
    pairs = {tuple(c):j for j,c in enumerate(ij)}
    i,j = [pairs[x,156] for x in (376,377)]
    assert db[j]-db[i]>64 and np.allclose(xyz[j]-xyz[i],[.02,0,0])
    mm = np.arange(-20,21)
    pts = np.tile(xyz[j],(len(mm),1))
    pts[:,0] += .001*mm
    if nic is not None:
        # Collect fresh Paths.a at this frequency, avoiding legacy field power.
        assert probe==2 and meta['key']=='bCPU9suPUw9.L1.42'
        assert nic['id']=='go2-ax210-vht80-pilot-1' and nic['tx_dbm']==TX_DBM
        assert nic['rx_height_m']==g['config']['rx_height_above_floor_m']
        assert nic['tx_height_m']==g['config']['ap_height_above_floor_m']
    if rotate or probe:
        assert weld and rotate in (0,1) and probe in (0,1,2)
        if probe==2:
            assert not total and not whole and diffraction==1 and thickness==120
            mm = np.arange(90,150)  # grid z, not millimetres, in the fan scan
            coords = [(290,int(z)) for z in mm]
            if nic is not None:
                coords.extend((x,200) for x in range(290,308))
                mm = np.arange(len(coords))
            pts = xyz[[pairs[p] for p in coords]]
        else:
            assert whole
    if total:
        if whole:
            assert len(xyz)==29262 and 0<=part<total
            subset = np.arange(len(xyz))
            if probe:
                subset = np.sort(np.random.default_rng(20261224).choice(subset,384,replace=False))
        else:
            subset = np.flatnonzero((ij[:,0]>=320)&(ij[:,0]<400)&(ij[:,1]>=130)&(ij[:,1]<180))
            assert len(subset)==2715
        ids = np.array_split(subset,total)[part]
        pts = xyz[ids]
        mm = ids
    rx = habitat_to_glb(pts,g['config']['rx_height_above_floor_m'])
    tx = habitat_to_glb([meta['site']['xyz']],g['config']['ap_height_above_floor_m'])[0]
    name = f'scan-{budget}-{thickness}-{diffraction}'
    if total:
        name = f'tile-{budget}-{thickness}-{diffraction}-{part}-{total}'
    if whole:
        assert total and weld and diffraction==1 and (budget==200000 or probe) and thickness==120
        name = 'full-'+name
    if weld:
        name = 'weld-'+name
    if rotate:
        # Vertical polarization and the four-element square array are invariant
        # under this rotation up to an antenna permutation for mean power.
        rx,tx = quarter_turn(rx),quarter_turn(tx)
        name = 'rot90-'+name
    if probe:
        name = ('fan-' if probe==2 else 'probe-')+name
    if nic is not None:
        name = nic['id']+'-'+name
    scratch = dest/name
    scratch.mkdir(exist_ok=True)
    world,structure = make_scene(g,scratch)
    if weld:
        world = welded_world(structure,scratch,thickness,rotate)
    if nic is not None:
        world.frequency = nic['center_hz']
        assert abs(float(np.asarray(world.frequency).item())-nic['center_hz'])<512
    if thickness!=120:
        list(world.radio_materials.values())[0].thickness = thickness/1000.
    print(name, 'material',[(k,str(v.thickness)) for k,v in world.radio_materials.items()])
    world.add(Transmitter(name='tx',position=tx.tolist(),power_dbm=TX_DBM))

    def batch(points):
        solver = PathSolver(deterministic=True)
        check = solver._image_method

        def guard(*a,**kw):
            if kw['paths'].buffer_size>=WIDE:
                raise Saturated
            return check(*a,**kw)
        solver._image_method = guard
        for m,p in enumerate(points):
            world.add(Receiver(name=f'rx-{m}',position=p.tolist()))
        try:
            paths = solver(world,max_depth=12,max_num_paths_per_src=WIDE,
                           samples_per_src=budget,los=True,specular_reflection=True,
                           diffuse_reflection=False,refraction=True,seed=86,
                           diffraction=bool(diffraction),edge_diffraction=diffraction==2)
            rows = extract(paths,len(points))
        except Saturated:
            rows = None
        finally:
            for m in range(len(points)):
                world.remove(f'rx-{m}')
        if rows is not None:
            return rows
        assert len(points)>1
        return sum((batch(part) for part in np.array_split(points,2)),[])

    output = []
    for b in range(0,len(mm),8):
        for raw in batch(rx[b:b+8]):
            # Same de-duplication rule as primary. Preserve diffracted components too.
            from objectnav_receiver_v2 import unique_rays
            if raw:
                seq = np.zeros((12,len(raw)),int)
                verts = np.zeros((12,len(raw),3))
                for q,(s,h,*_) in enumerate(raw):
                    if s:
                        seq[:len(s),q],verts[:len(s),q] = s,h
                keep = unique_rays(seq,verts,np.array([r[2] for r in raw]),np.array([r[6] for r in raw]))
                row = [r for q,r in enumerate(raw) if keep[q]]
            else:
                row = []
            if total:
                output.append((float(power(row)),len(row),sum(8 in r[0] for r in row)))
                continue
            top = sorted(row,key=lambda r:-abs(r[3]))
            rays = [dict(types=seq,vertices=v,tau=t,real=a.real,imag=a.imag,theta=h,phi=p,
                         db=float(TX_DBM+20*np.log10(abs(a)))) for seq,v,t,a,h,p,spec in top if abs(a)]
            if nic is not None:
                output.append(dict(ij=coords[len(output)],rays=rays))
            else:
                output.append(dict(mm=int(mm[len(output)]),db=power(row) if row else None,rays=rays))
        if total:
            print(b,len(output))
            continue
        if nic is not None:
            print(b,len(output))
            continue
        print(b,[round(v['db'],1) if v['db'] else None for v in output[b:]])
    if total:
        data = np.asarray(output)
        assert len(output)==len(ids)
        np.savez_compressed(dest/(name+'.npz'),model=MODEL,field=meta['field'],
                            ids=ids,db=data[:,0],count=data[:,1],diff=data[:,2],
                            turns=rotate,probe=probe,budget=budget)
        return
    if nic is not None:
        data = dict(profile=nic,source_field=meta['field'],site=meta['key'],turns=rotate,
                    budget=budget,tx=tx.tolist(),rx=rx.tolist(),samples=output)
        (dest/(name+'.json')).write_text(json.dumps(data,allow_nan=False))
        return
    data = dict(model=MODEL,field=meta['field'],grid=[377,156],tx=tx.tolist(),rx=rx.tolist(),
                budget=budget,weld=weld,mm_thickness=thickness,diffraction=diffraction,samples=output)
    if probe==2:
        data.update(grid=[290,90],turns=rotate,probe=probe)
        for sample in output:
            sample['grid_z'] = sample.pop('mm')
    (dest/(name+'.json')).write_text(json.dumps(data,allow_nan=False))


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]),*map(int,sys.argv[3:]))
