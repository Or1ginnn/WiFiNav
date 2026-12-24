"""Contrast NVIDIA's power-only RadioMapSolver with the fixed-site CSI pilot."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

import numpy as np


def run(out, deep, packets_only=False):
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    from sionna.rt import RadioMapSolver, Transmitter
    from scipy.spatial import cKDTree
    from audit_objectnav_ap_receiver import make_scene, simulate, TX_DBM, WAVELENGTH
    from run_objectnav_ap_radio import habitat_to_glb
    from wifinav_body_radio import offsets, channel
    from wifinav_channel import MODEL
    from wifinav_radio_fast import WIDE, RAYS, DEPTH
    dr.set_thread_count(4)
    meta = json.loads((out/'meta.json').read_text())
    assert meta['model']==MODEL and meta['inputs']==sha256((out/'inputs.npz').read_bytes()).hexdigest()
    xyz = np.load(out/'inputs.npz')['xyz']
    g = meta['g']
    tx = habitat_to_glb([meta['site']['xyz']],g['config']['ap_height_above_floor_m'])[0]
    rx = habitat_to_glb(xyz,g['config']['rx_height_above_floor_m'])
    assert np.ptp(rx[:,2])<1.e-6
    center = (rx.max(0)+rx.min(0))/2
    grid = .02
    size = (np.rint(np.ptp(rx,axis=0)[:2]/grid)+1)*grid - 1.e-6  # ceil in float32
    with TemporaryDirectory(dir=out) as tmp:
        if not packets_only:
            start = time.monotonic()
            world, structure = make_scene(g, Path(tmp))
            world.add(Transmitter(name="ap", position=tx.tolist(), power_dbm=TX_DBM))
            solver = RadioMapSolver()
            setup = time.monotonic()-start
            readings, timings = [], []
            budgets = [1_000_000]*100 if deep else [RAYS]+[1_000_000]*4
            for j, n in enumerate(budgets):
                begin = time.monotonic()
                rm = solver(world, center=center.tolist(), size=size.tolist(), orientation=[0.,0.,0.],
                            cell_size=[grid,grid], samples_per_tx=n, seed=(186 if deep else 86)+j, max_depth=DEPTH,
                            los=True, specular_reflection=True, refraction=True, diffuse_reflection=False,
                            diffraction=False)
                rss = np.array(rm.rss,dtype=float)[0]
                centers = np.array(rm.cell_centers,dtype=float).reshape(-1,3)
                timings.append(time.monotonic()-begin)
                d, ids = cKDTree(centers).query(rx)
                print(n,rss.shape,timings[-1],d.max(),flush=True)
                assert d.max()<1.e-5 and len(np.unique(ids))==len(ids) and np.isfinite(rss).all() and (rss>=0).all()
                readings.append(rss.ravel()[ids])
                print('zero',int((readings[-1]==0).sum()),flush=True)
            target = 'deep.npz' if deep else 'radio.npz'
            np.savez_compressed(out/target,watts=readings,seconds=timings,setup=setup,field=meta['field'])
            if not deep:
                return
            world.remove('ap')
        # Reconstruct actual noisy packets for a deterministic subset of the grid.
        world, structure = make_scene(g,Path(tmp))
        from wifinav_radio_fast import initialize
        initialize()
        dr.set_thread_count(2)
        ids = np.arange(16)
        offset = np.tile(offsets(0.,WAVELENGTH),(len(ids),1,1))
        parts = []
        _, packets, evidence = simulate(world,structure,g,dict(floor=meta['fid'],case='offline-power-only'),
                                       xyz[ids],offset,max_interactions=DEPTH,deterministic=True,
                                       consolidate_rays=True,ray_samples=RAYS,path_limit=WIDE,components=parts)
        for p, obs, stats in zip(parts,packets,evidence):
            dbm, rssi, csi = channel(p,0.,WAVELENGTH)
            assert abs(dbm-stats['clean_dbm'])<1.e-7 and (obs is None)==(csi is None)
            if obs is not None:
                assert abs(rssi-obs[0])<1.e-7 and obs[1].shape==(4,64)
                np.testing.assert_allclose(csi,obs[1],rtol=1e-12,atol=0)
        print('packet check passed',len(parts),sum(p is not None for p in packets),[e['paths'] for e in evidence])
        np.savez(out/'packets_isolated.npz',ids=ids,clean=[r['clean_dbm'] for r in evidence],
                 available=[r['available'] for r in evidence],model=MODEL)


if __name__=='__main__':
    assert __debug__
    run(Path(sys.argv[1]), '--deep' in sys.argv, '--packets' in sys.argv)
