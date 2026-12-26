"""Frozen pilot replays and observable-only extracts. Run under the isolated RF environment."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_ap_phase_eval import jobs
from wifinav_ap_phase_pilot import BINS, RADIO, phases
from wifinav_csi_repeat import CONFIRM, PILOT, weighted
from wifinav_joint import synth
from wifinav_spectral_pilot import spectral
from wifinav_stage1_compare import digest, read


def bounds(root, name):
    # Only used in the named offline control. No AP sites, validity or gains.
    f = root/'assets/fields'/(name.split(':')[0]+'.npz')
    with np.load(f) as z:
        if z['floor'] != name.split(':')[0]:
            raise ValueError('wrong floor')
        xy = z['xyz'][:, [0, 2]]*[1, -1]
    return np.stack([xy.min(axis=0), xy.max(axis=0)])


def extract(p, task, root, seed, mode, split):
    if (str(p['task']) != task or not np.array_equal(p['bins'], BINS) or p['rotated']
            or json.loads(str(p['profile'])) != RADIO):
        raise ValueError('changed feature inputs')
    valid, xyz = p['valid'], p['rx']
    if not valid.any(axis=0).all():
        raise ValueError('empty AP')
    h = p['csi'][valid][:, :, 0].astype(complex)
    rssi = p['aligned_dbm']
    check = p['powers'][None, :]+10*np.log10(np.mean(abs(p['csi'].astype(complex))**2,
                                                     axis=(2, 3, 4)))
    np.testing.assert_allclose(check[valid], rssi[valid], rtol=0, atol=.0001)
    phase = np.zeros(valid.shape+(2,), dtype=complex)
    phase[valid] = phases(h)
    return dict(task=task, split=split, mode=mode, seed=seed, xy=xyz[:, [0, 2]]*[1, -1],
                yaw=p['baseline_yaw'], s=p['s'], route=p.get('route', np.zeros(len(xyz), int)),
                valid=valid, rssi=rssi, phase=phase, bounds=bounds(root, task),
                truth=p['tx'][:, [0, 2]]*[1, -1])


def pilot(item, joint, cache, val, dest, variant):
    task = item['task']
    f = task.split(':')[0]+'.npz'
    path = joint/'inputs'/f
    if digest(path) != item['sha256']:
        raise ValueError('wrong pilot source')
    x, base = read(path), read(joint/'fixed'/f)
    for arm in CONFIRM[0].T:
        seed = int(arm[0])
        if variant:
            z = read(variant/str(seed)/f)
            if z['source'] != item['sha256'] or z['seed'] != seed:
                raise ValueError('unmatched candidate')
            modes = dict(continuity=dict(base, **z))
        else:
            z = read(cache/'fit'/str(seed)/f)
            if z['source'] != item['sha256'] or not np.array_equal(z['seeds'], arm):
                raise ValueError('unmatched replication')
            u = dict(base, **z, seed=seed)
            modes = {k: weighted(u, k) for k in ('late_field', 'pair_field')}
            modes['single'] = dict(base, seed=seed, taps=z['base'], offsets=z['base_ptr'],
                                   through=z['base_through'])
        for label, trace in modes.items():
            p = synth(x, trace, RADIO)
            if not p['valid'].all():
                raise ValueError('incomplete pilot')
            q = extract(p, task, val, seed, label, 'pilot')
            q['spread'] = spectral(p['csi'].reshape(-1, 2, 242), p['bins'])[:, :, 0]
            q['correction'] = p['correction_db']
            write(dest, q)
    return task


def write(folder, q):
    path = folder/(str(q['task']).replace(':', '_')+'_'+q['mode']+'_'+str(q['seed'])+'.npz')
    with path.open('xb') as stream:
        np.savez(stream, **q)


def frozen(job, dest):
    root, split, row, _ = job
    name = row['task']
    f = root/'packets'/(name.replace(':', '_')+'.npz')
    if hashlib.sha256(f.read_bytes()).hexdigest() != row['packets']:
        raise ValueError('changed packet')
    with np.load(f) as z:
        keys = ('valid', 'rx', 'csi', 's', 'baseline_yaw', 'tx', 'task', 'aligned_dbm',
                'powers', 'bins', 'profile', 'rotated', 'trace_seed')
        p = {k: z[k] for k in keys}
    if p['valid'].sum() != row['counts']['usable'] or p['trace_seed'] != 86:
        raise ValueError('wrong frozen run')
    write(dest, extract(p, name, root, 86, 'frozen', split))
    return name


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ('joint', 'cache', 'val', 'train', 'dest'):
        cli.add_argument(key, type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument('--variant', type=Path)
    group.add_argument('--full', action='store_true')
    cli.add_argument('--workers', type=int, default=5)
    args = cli.parse_args()
    args.dest.mkdir()
    if args.full:
        fn = partial(frozen, dest=args.dest)
        todo = list(jobs(args.val, 'val', 60))+list(jobs(args.train, 'train', 60))
        if len(todo) != 1000:
            raise ValueError('incomplete task list')
    else:
        manifest = args.joint/'inputs/manifest.json'
        if digest(manifest) != PILOT:
            raise ValueError('wrong input manifest')
        todo = json.loads(manifest.read_text())['pilot']
        fn = partial(pilot, joint=args.joint, cache=args.cache, val=args.val,
                     dest=args.dest, variant=args.variant)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for i, name in enumerate(pool.map(fn, todo), 1):
            if i % 100 == 0 or not args.full:
                print(i, name, flush=True)
