"""Enumerate first-order mirror paths independently, checking occlusion on both legs."""
import json
import os
import sys
from pathlib import Path

import numpy as np


def run(folder, dest, fan=False):
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    from audit_objectnav_ap_reproduction import StructuralRays
    from run_rss_multiwall_pilot import mesh_hits, CATEGORIES
    g = json.loads((folder/'meta.json').read_text())
    scan = 'fan-weld-scan-200000-120-1.json' if fan else 'scan-200000-120-0.json'
    pos = 'grid_z' if fan else 'mm'
    src = json.loads((dest/scan).read_text())
    assert src['field']==g['field']
    tx = np.array(src['tx'])
    structure = StructuralRays(g['g'])
    params = mi.traverse(structure.scene.shapes()[0])
    verts = np.asarray(params['vertex_positions']).reshape(-1,3).astype(float)
    faces = np.asarray(params['faces']).reshape(-1,3)
    a,b,c = verts[faces].transpose(1,0,2)
    u,v = b-a,c-a
    def dot(x,y):
        return (x*y).sum(axis=1)
    normal = np.cross(u,v)
    length = np.linalg.norm(normal,axis=1)
    normal /= np.where(length>0,length,1)[:,None]
    dt = dot(tx-a,normal)
    mirrored = tx-2*dt[:,None]*normal
    uu,uv,vv = dot(u,u),dot(u,v),dot(v,v)
    denom = np.where(length>0,length**2,1)
    rows = []
    for p,sample in zip(src['rx'],src['samples']):
        rx = np.asarray(p)
        drx = dot(rx-a,normal)
        same = (dt*drx>0)&(length>1.e-9)
        r = drx/np.where(same,drx+dt,1)
        q = rx+(mirrored-rx)*r[:,None]
        w = q-a
        wu,wv = dot(w,u),dot(w,v)
        x = (wu*vv-wv*uv)/denom
        y = (wv*uu-wu*uv)/denom
        ids = np.flatnonzero(same & (x>=0)&(y>=0)&(x+y<=1))
        blocked = np.zeros(len(ids),bool)
        for end in (tx,rx):
            hits,_ = mesh_hits(structure.scene,structure.tags,np.repeat(end[None,:],len(ids),axis=0),
                               q[ids],.0001,64)
            blocked |= np.array([bool(h) for h in hits],bool)
        row = []
        for i in ids[~blocked]:
            row.append(dict(face=int(i),point=q[i].tolist(),tag=CATEGORIES[structure.tags[i]],
                            vertices=verts[faces[i]].tolist(),normal=normal[i].tolist(),
                            area=float(length[i]/2),distance=float(np.linalg.norm(mirrored[i]-rx))))
        rows.append({pos:sample[pos],'paths':row})
        print(sample[pos],len(ids),len(row),[v['face'] for v in row][:6])
    filename = 'fan-mirror.json' if fan else 'mirror.json'
    (dest/filename).write_text(json.dumps(dict(field=src['field'],rows=rows),allow_nan=False))


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]),*map(int,sys.argv[3:]))
