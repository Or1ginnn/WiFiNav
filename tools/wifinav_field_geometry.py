"""Independent line of sight audit of the exact structural mesh used by Sionna."""
import json
import os
from pathlib import Path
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
    from run_rss_multiwall_pilot import CATEGORIES, mesh_hits
    m = json.loads((folder/'meta.json').read_text())
    g = m['g']
    with np.load(folder/'fields.npz') as z:
        assert z['field']==m['field']
        xyz = z['xyz']
    cfg = g['config']
    structure = StructuralRays(g)
    tx = habitat_to_glb([m['site']['xyz']],cfg['ap_height_above_floor_m'])[0]
    rx = habitat_to_glb(xyz,cfg['rx_height_above_floor_m'])
    hits,ranges = mesh_hits(structure.scene,structure.tags,np.repeat(tx[None,:],len(rx),axis=0),
                            rx,cfg['ray_epsilon_m'],cfg['max_hits_per_ray'])
    print(CATEGORIES,structure.mesh_metadata)
    n = max(map(len,hits))
    d = np.full((len(hits),n),np.nan)
    k = np.full(d.shape,-1,np.int8)
    for i,row in enumerate(hits):
        for j,(dist,label) in enumerate(row):
            d[i,j],k[i,j] = dist,CATEGORIES.index(label)
    print('distance',ranges.min(),ranges.max(),'counts',np.bincount((k>=0).sum(axis=1)))
    print('nearby pairs within 20 cm',np.sum(np.diff(d,axis=1)<.2))
    np.savez_compressed(dest/'lines.npz',xyz=xyz,tx=tx,rx=rx,hits=d,tags=k,labels=CATEGORIES,
                        field=m['field'],ranges=ranges)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
