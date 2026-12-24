"""Count open edges before and after welding identical positions, without changing the dataset."""
import json
import os
from pathlib import Path
import sys
import numpy as np


def count(faces, representatives):
    edges = np.vstack([faces[:,[i,(i+1)%3]] for i in range(3)])
    _,mult = np.unique(np.sort(representatives[edges],axis=1),axis=0,return_counts=True)
    return dict(vertices=int(len(np.unique(representatives))),edges=len(mult),open=int((mult==1).sum()),
                multiple=int((mult>2).sum()))


def run(folder,dest):
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    from audit_objectnav_ap_receiver import make_scene
    meta = json.loads((folder/'meta.json').read_text())
    world,structure = make_scene(meta['g'],dest)
    out = {}
    for label,shp in [('source',structure.scene.shapes()[0]),('rt',world.mi_scene.shapes()[0])]:
        p = mi.traverse(shp)
        v = np.asarray(p['vertex_positions']).reshape(-1,3)
        f = np.asarray(p['faces']).reshape(-1,3)
        x,rep = np.unique(v,axis=0,return_inverse=True)
        info = dict(faces=len(f),raw=count(f,np.arange(len(v))),welded=count(f,rep.reshape(-1)))
        print(label,info)
        out[label] = info
    (dest/'edges.json').write_text(json.dumps(out))


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
