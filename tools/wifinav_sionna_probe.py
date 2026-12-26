"""Sionna RT 2.2.0 adapter for the three-solver rectangular scene check."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

import numpy as np


def run(file, output, batch_size=64, seed=86, rays=200_000):
    import mitsuba as mi
    mi.set_variant(os.environ.get("WIFINAV_RAY_VARIANT", "llvm_ad_mono_polarized"))
    from sionna.rt import PathSolver, PlanarArray, RadioMaterial, Receiver, Scene, Transmitter
    import trimesh

    start = time.perf_counter()
    raw = file.read_bytes()
    cfg = json.loads(raw)
    fc = float(cfg['fc_hz'])
    freqs = fc + np.asarray(cfg['offset_hz'], dtype=float)
    body = {'type': 'scene'}
    with tempfile.TemporaryDirectory() as scratch:
        for i, wall in enumerate(cfg['walls']):
            name = f'mat-{i}'
            mesh = Path(scratch)/f'wall-{i}.ply'
            trimesh.Trimesh(vertices=wall['xyz'], faces=[[0, 1, 2], [0, 2, 3]],
                            process=False).export(mesh)
            mat = RadioMaterial(name=name, thickness=float(wall['thickness']),
                                relative_permittivity=float(wall['eps_r']),
                                conductivity=float(wall['sigma']))
            body[f'surface-{i}'] = {'type': 'ply', 'filename': str(mesh), name: mat}
        world = Scene(mi_scene=mi.load_dict(body))
    world.frequency = fc
    world.tx_array = world.rx_array = PlanarArray(num_rows=1, num_cols=1,
                                                  pattern='iso', polarization='V')
    world.add(Transmitter(name='tx', position=cfg['tx'], power_dbm=cfg['tx_dbm']))
    solve = PathSolver(deterministic=True)
    rx = cfg['rx']
    h = np.zeros((len(rx), len(freqs)), complex)
    count = np.zeros(len(rx), int)
    for start_i in range(0, len(rx), batch_size):
        batch = rx[start_i:start_i + batch_size]
        for i, p in enumerate(batch):
            world.add(Receiver(name=f'rx-{i}', position=p))
        paths = solve(world, max_depth=2, max_num_paths_per_src=2_000_000,
                      samples_per_src=rays, los=True, specular_reflection=True,
                      diffuse_reflection=False, refraction=False, diffraction=False,
                      edge_diffraction=False, seed=seed)
        a, b = paths.a
        gain = (np.asarray(a, float) + 1j*np.asarray(b, float))[:, 0, 0, 0, :]
        delay = np.asarray(paths.tau, float)[:, 0, :]
        valid = np.asarray(paths.valid)[:, 0, :]
        for i, ok in enumerate(valid):
            count[start_i+i] = ok.sum()
            h[start_i+i] = gain[i, ok] @ np.exp(-2j*np.pi*delay[i, ok, None]*freqs)
            world.remove(f'rx-{i}')
    elapsed = time.perf_counter()-start
    np.savez_compressed(output, h=h, count=count, seed=seed, rays=rays, seconds=elapsed,
                        scene_sha256=hashlib.sha256(raw).hexdigest())
    print(file, len(rx), np.unique(count, return_counts=True), elapsed, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('scenes', nargs='+', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--batch-size', type=int, default=64)
    p.add_argument('--seed', type=int, default=86)
    p.add_argument('--rays', type=int, default=200_000)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for scene in args.scenes:
        run(scene, args.out/(scene.stem+'.npz'), args.batch_size, args.seed, args.rays)
