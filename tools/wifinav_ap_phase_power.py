"""Exploratory range constraint using only relative CSI power over each path."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_ap_phase_pilot import expected, phases, square, describe
from wifinav_ap_phase_eval import MANIFESTS, jobs


def blocks(xy, h, arc):
    # Average on contiguous 20 cm intervals before converting to dB.
    idx = np.floor((arc-arc[0])/.20).astype(int)
    ptr = np.r_[0, 1+np.flatnonzero(np.diff(idx))]
    size = np.diff(np.r_[ptr, len(xy)])
    centers = np.add.reduceat(xy, ptr, axis=0)/size[:, None]
    p = np.mean(abs(h)**2, axis=(1, 2))
    obs = 10*np.log10(np.add.reduceat(p, ptr)/size)
    return centers, obs-obs.mean()


def joint_score(points, xy, yaw, z, block_xy, obs):
    scale = 1.-np.cos(np.deg2rad(30))
    values = []
    for i in range(0, len(points), 384):
        pts = points[i:i+384]
        u = expected(xy, yaw, pts)
        similarity = np.cos(u)*z.real+np.sin(u)*z.imag
        direction = (scale/(scale+1.-similarity)).mean(axis=1)
        # Distance-squared falloff with a 1 m nominal height difference.
        dx = pts[:, 0, None]-block_xy[:, 0]
        dy = pts[:, 1, None]-block_xy[:, 1]
        profile = -10*np.log10(dx*dx+dy*dy+1.)
        profile -= profile.mean(axis=1, keepdims=True)
        # Equal-weight bounded scores. Six dB is about a doubling in distance.
        power = (1./(1.+((profile-obs)/6.)**2)).mean(axis=1)
        values.append(np.column_stack((direction, power, .5*(direction+power))))
    return np.vstack(values)


def fit(xy, yaw, h, arc):
    z = phases(h)[:, 1]
    bxy, obs = blocks(xy, h, arc)
    center = xy.mean(axis=0)
    inner, outer = square(15, .30), square(60, 1.5)
    pool = np.vstack([inner, outer[(abs(outer) > 15+1e-8).any(axis=1)]])+center
    s = joint_score(pool, xy, yaw, z, bxy, obs)
    estimates = []
    for col in range(3):
        x = pool[s[:, col].argmax()]
        for size, step in [(1.5, .30), (.30, .05)]:
            if size == 1.5 and not (abs(x-center)>15.+1e-8).any():
                continue
            p = x + square(size, step)
            p = p[np.all(abs(p-center)<=60.+1e-8, axis=1)]
            v = joint_score(p, xy, yaw, z, bxy, obs)
            x = p[v[:, col].argmax()]
        estimates.append(x)
    return np.asarray(estimates)


def run_one(job):
    root, label, row, _ = job
    name = row['task']
    file = root/'packets'/(name.replace(':', '_')+'.npz')
    if hashlib.sha256(file.read_bytes()).hexdigest() != row['packets']:
        raise ValueError('unexpected packet file')
    with np.load(file) as z:
        valid, csi, rx, arc, yaw = (z[k] for k in ['valid', 'csi', 'rx', 's', 'baseline_yaw'])
        results = []
        for ap in range(valid.shape[1]):
            m = valid[:, ap]
            xy = rx[m][:, [0, 2]]*[1, -1]
            p = fit(xy, yaw[m], csi[m, ap, :, 0].astype(complex), arc[m])
            results.append(p)
        estimates = np.array(results)
        truth = z['tx'][:, [0, 2]]*[1, -1]
        errors = np.linalg.norm(estimates-truth[:, None], axis=-1)
        return dict(task=name, split=label, error_m=errors.tolist(), links=int(valid.sum()),
                    disagreement_m=np.linalg.norm(estimates[:, 0]-estimates[:, 2], axis=1).tolist())


def report(rows):
    e = np.vstack([r['error_m'] for r in rows])
    out = {k: describe(d) for k, d in zip(['phase', 'power', 'joint'], e.T)}
    same = np.concatenate([r['disagreement_m'] for r in rows]) <= 2.
    out['agree_only'] = describe(e[same, 2]) if same.any() else None
    out.update(improved=int((e[:, 2]<e[:, 0]-1e-6).sum()),
               worse=int((e[:, 2]>e[:, 0]+1e-6).sum()), links=sum(r['links'] for r in rows))
    return out


def run(val, train, reference, output, workers):
    src = json.loads(reference.read_text())
    if src['manifests'] != MANIFESTS or src['half_m'] != 60:
        raise ValueError('wrong comparison')
    todo = list(jobs(val, 'val', 60))+list(jobs(train, 'train', 60))
    out = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for item, old in zip(pool.map(run_one, todo, chunksize=2), src['tasks'], strict=True):
            if item['task'] != old['task'] or item['links'] != old['links']:
                raise ValueError('task mismatch')
            np.testing.assert_allclose(np.array(item['error_m'])[:, 0],
                                       np.array(old['error_m'])[:, 3], atol=1e-8, rtol=0.)
            out.append(item)
            if len(out) % 100 == 0:
                print(len(out), flush=True)
    scores = {k: report([r for r in out if r['split']==k]) for k in MANIFESTS}
    scores['all'] = report(out)
    output.write_text(json.dumps(dict(summary=scores, tasks=out), allow_nan=False)+'\n')
    print(scores['all'])


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('val', 'train', 'reference', 'output'):
        cli.add_argument(name, type=Path)
    cli.add_argument('--workers', type=int, default=2)
    run(**vars(cli.parse_args()))
