"""Run one common WiFiNav CSI scene in Witwin Channel 0.6 on a selected CUDA GPU.

Usage: python tools/wifinav_witwin_probe.py scene.json [more.json ...] --out results/
The JSON describes a single transmitter, a list of point receivers and planar
convex wall polygons in metres. Frequencies are offsets from the carrier in Hz.
Output h is dimensionless, uncalibrated and ordered by receiver then frequency.
"""
import argparse
from dataclasses import replace
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import time

import numpy as np


def normalize_vertical_paths(paths):
    """Express the projected world-Z dipoles in the local unit vertical basis.

    At a direction with zenith angle theta, projecting world Z onto the
    transverse plane gives a vector of length sin(theta). Witwin applies it
    at both endpoints. Divide only by these geometric factors, preserving
    material losses, delay, polarization transport and the complex phase.
    """
    import torch

    factor = torch.sin(paths.theta_t)*torch.sin(paths.theta_r)
    if (factor[paths.valid] < 1e-5).any():
        raise ValueError('Unit vertical polarization is ill-conditioned near the zenith or nadir')
    factor = torch.where(paths.valid, factor, 1.)
    return replace(paths, a=paths.a/factor.unsqueeze(-1))


def solve_scene(scene, chunk, normalize_vertical=False):
    import torch
    from witwin.channel.path import Config, solve
    from witwin.core import AntennaState, Mesh, PhysicalMaterial, Scene, Structure

    structures = []
    for i, wall in enumerate(scene['walls']):
        vertices = torch.tensor(wall['xyz'], dtype=torch.float32)
        faces = [[0, j, j+1] for j in range(1, len(vertices)-1)]
        mesh = Mesh(vertices, torch.tensor(faces, dtype=torch.int64), recenter=False)
        material = PhysicalMaterial(eps_r=float(wall['eps_r']), sigma_e=float(wall['sigma']),
                                    thickness_m=float(wall['thickness']), geometry_mode='thin_sheet')
        structures.append(Structure(mesh, material, name=f'wall_{i}'))

    config = Config(max_depth=2, components={'los', 'reflection'}, discovery='exhaustive')
    antenna = dict(pattern='isotropic', polarization=[0., 0., 1.])
    offsets = torch.tensor(scene['offset_hz'], dtype=torch.float32, device='cuda')
    response, count, metadata = [], [], []
    with torch.no_grad():
        for start in range(0, len(scene['rx']), chunk):
            positions = scene['rx'][start:start+chunk]
            endpoints = [AntennaState(1, 'tx', scene['tx'], power_w=1., **antenna)]
            endpoints.extend(AntennaState(i+2, 'rx', pos, **antenna)
                             for i, pos in enumerate(positions))
            paths = solve(Scene(structures=structures, endpoints=endpoints), config,
                          reference_frequency_hz=float(scene['fc_hz']))
            if normalize_vertical:
                paths = normalize_vertical_paths(paths)
            # The carrier phase is in paths.a. Preserve absolute propagation
            # delays when shifting to subcarriers, including across antennas.
            h = paths.cfr(offsets, normalize_delays=False)
            response.append(h.reshape(len(positions), len(offsets)).cpu().numpy())
            count.append(paths.num_paths.reshape(len(positions)).cpu().numpy())
            metadata.append(paths.metadata)
    return np.vstack(response), np.concatenate(count), metadata


def run(src, dest, chunk=256, normalize_vertical=False):
    start = time.perf_counter()
    raw = Path(src).read_bytes()
    scene = json.loads(raw)
    if chunk < 1 or not scene['rx'] or not scene['offset_hz']:
        raise ValueError('Need at least one receiver, one frequency and a positive batch size')
    h, count, metadata = solve_scene(scene, chunk, normalize_vertical)
    if not np.isfinite(h).all() or (count < 0).any() or np.any(h[count == 0] != 0):
        raise ValueError('Invalid path count or frequency response')
    if not all(m.get('complete') is True for m in metadata):
        raise ValueError('Witwin reported an incomplete search')
    record = dict(scene_sha256=sha256(raw).hexdigest(),
                  tool_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  packages={name: version(name) for name in ('witwin-channel', 'witwin', 'torch')},
                  fc_hz=scene['fc_hz'], walls=len(scene['walls']), batch_size=chunk,
                  normalize_vertical=normalize_vertical,
                  rx=len(count), missing=int((count == 0).sum()), n_offsets=h.shape[1],
                  elapsed_s=time.perf_counter()-start)
    print(src, json.dumps(record), flush=True)
    np.savez_compressed(dest, h=h, count=count, seconds=record['elapsed_s'],
                        normalize_vertical=normalize_vertical,
                        scene_sha256=record['scene_sha256'], tool_sha256=record['tool_sha256'])
    Path(str(dest)+'.json').write_text(json.dumps(dict(record, metadata=metadata), indent=2, default=str))
    return h, count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scenes', nargs='+', type=Path)
    parser.add_argument('--out', type=Path, help='Destination directory for all scene results')
    parser.add_argument('--batch-size', type=int, default=256)
    parser.add_argument('--normalize-vertical', action='store_true',
                        help='Express both antennas in the local unit vertical basis')
    args = parser.parse_args()
    if args.out is None:
        if len(args.scenes) != 2 or args.scenes[1].suffix != '.npz':
            parser.error('Specify --out DIRECTORY or pass one JSON and an output .npz path')
        run(args.scenes[0], args.scenes[1], args.batch_size, args.normalize_vertical)
    else:
        if len({scene.stem for scene in args.scenes}) != len(args.scenes):
            parser.error('Each input must have a unique stem')
        args.out.mkdir(parents=True, exist_ok=True)
        for scene in args.scenes:
            run(scene, args.out/(scene.stem+'.npz'), args.batch_size, args.normalize_vertical)
