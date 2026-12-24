"""Project selected single-reflection faces to a fixed floor, checking both legs."""
from pathlib import Path
import json
import os
import sys

import numpy as np


def run(folder, dest):
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    from audit_objectnav_ap_reproduction import StructuralRays
    from run_objectnav_ap_radio import habitat_to_glb
    from run_rss_multiwall_pilot import mesh_hits, CATEGORIES
    meta = json.loads((folder/'meta.json').read_text())
    assert meta['key']=='bCPU9suPUw9.L1.42'
    g = meta['g']
    with np.load(folder/'fields.npz') as z:
        assert z['field']==meta['field']
        xyz = z['xyz']
    rx = habitat_to_glb(xyz,g['config']['rx_height_above_floor_m'])
    tx = habitat_to_glb([meta['site']['xyz']],g['config']['ap_height_above_floor_m'])[0]
    structure = StructuralRays(g)
    params = mi.traverse(structure.scene.shapes()[0])
    verts = np.asarray(params['vertex_positions']).reshape(-1,3).astype(float)
    faces = np.asarray(params['faces']).reshape(-1,3)
    # Faces selected by independent first-order enumeration along the 60-point scan.
    selected = np.array([4846,4860,4859])
    visible = np.zeros((len(selected),len(rx)),bool)
    for k,face in enumerate(selected):
        assert CATEGORIES[structure.tags[face]]=='door'
        a,b,c = verts[faces[face]]
        u,v = b-a,c-a
        normal = np.cross(u,v)
        normal /= np.linalg.norm(normal)
        dt = (tx-a) @ normal
        drx = (rx-a) @ normal
        same = dt*drx>0
        mirrored = tx-2*dt*normal
        ratio = drx/np.where(same,drx+dt,1)
        q = rx+(mirrored-rx)*ratio[:,None]
        x,y = np.linalg.lstsq(np.column_stack([u,v]),(q-a).T,rcond=None)[0]
        ids = np.flatnonzero(same & (x>=0)&(y>=0)&(x+y<=1))
        visible[k,ids] = True
        for end in (np.broadcast_to(tx,rx.shape),rx):
            hits,_ = mesh_hits(structure.scene,structure.tags,end[ids],q[ids],.0001,64)
            visible[k,ids] &= np.array([not h for h in hits],bool)
        print(face,len(ids),visible[k].sum())
    np.savez_compressed(dest/'door.npz',faces=selected,visible=visible,field=meta['field'],xyz=xyz)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
