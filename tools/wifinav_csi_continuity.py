"""Causal virtual-source consistency of multipath candidates on frozen pilot tracks."""
import argparse
import json
from pathlib import Path

import numpy as np

from wifinav_csi_budget import PILOT
from wifinav_csi_repeat import CONFIRM
from wifinav_stage1_compare import digest, read
from wifinav_stage1_diagnose import C, RADIO, TOL_M, TOL_VECTOR


def visible(prev, current, delta):
    """Match virtual sources one-to-one. No phases or packet power are shared.

    prev/current are vectors (length times arrival direction) in GLB coordinates.
    The specular virtual source should stay fixed as the receiver moves.
    Diffraction may violate this approximation, so a mismatch only removes the
    extra credit given to spatially corroborated late paths.
    """
    if not len(prev) or not len(current):
        return np.zeros(len(current), bool)
    prediction = prev - delta
    d = np.linalg.norm(prediction, axis=1)
    r = np.linalg.norm(current, axis=1)
    if (d <= 0).any() or (r <= 0).any():
        raise ValueError('undefined path direction')
    residual = np.abs(d[:, None] - r)
    # A static image within 1 mm in radial residual already satisfies
    # |distance change| <= receiver displacement + 1 mm by triangle inequality.
    u = prediction/d[:, None]
    v = current/r[:, None]
    err = np.maximum(0., 2.-2.*(u @ v.T))/TOL_VECTOR**2
    cost = (residual/TOL_M)**2+err
    cost[(residual > TOL_M) | (err > 1.)] = np.inf
    i = np.argmin(cost, axis=0)
    j = np.arange(len(r))
    return np.isfinite(cost[i, j]) & (cost.argmin(axis=1)[i] == j)


def gate(rx, route, taps, ptr, support):
    """Keep the two-search repeatability weight; raise it only for supported late taps."""
    lengths = np.diff(ptr)
    n = len(rx)
    if (n == 0 or rx.shape != (n, 3) or route.shape != (n,) or not len(lengths)
            or len(lengths) % n or ptr[0] != 0 or ptr[-1] != len(taps)
            or np.any(lengths <= 0) or taps.shape != (len(support), 5)
            or not np.isfinite(rx).all() or not np.isfinite(taps).all()
            or np.any(taps[:, 2] <= 0) or not np.isin(support, [.25, .5, .75, 1.]).all()
            or not (support[ptr[:-1]] == 1.).all()):
        raise ValueError('invalid four-search table')
    points = rx[:, [0, 2, 1]] * [1., -1., 1.]
    theta, phi = taps[:, 3:].T
    rays = np.stack([np.sin(theta)*np.cos(phi), np.sin(theta)*np.sin(phi), np.cos(theta)], 1)
    rays *= (C*taps[:, 2])[:, None]
    corroborated = np.zeros(len(taps), bool)
    for k in range(1, len(lengths)):
        j = k % n
        if j == 0 or route[j] != route[j-1]:
            continue
        delta = points[j]-points[j-1]
        if not 0 < np.linalg.norm(delta) <= .021:
            continue
        a, b, c = ptr[k-1:k+2]
        # The first tap is the deterministic, possibly penetrating direct component.
        corroborated[b+1:c] = visible(rays[a+1:b], rays[b+1:c], delta)
    count = 4*support
    gain = count*(count-1)/12
    excess = taps[:, 2] - np.repeat(taps[ptr[:-1], 2], lengths)
    late = excess >= 1./RADIO['bandwidth_hz']
    trust = late & corroborated
    gain[trust] = support[trust]
    return gain, late, trust


def render(item, joint, fit, arm, out):
    f = item['task'].split(':')[0]+'.npz'
    src, base = joint/'inputs'/f, joint/'fixed'/f
    cache = fit/str(arm[0])/f
    x, ref, table = read(src), read(base), read(cache)
    sig = item['sha256']
    if (sig != digest(src) or ref['source'] != sig or table['source'] != sig
            or not np.array_equal(table['seeds'], arm) or x['task'] != item['task']
            or int(ref['carrier']) != RADIO['center_hz'] or bool(ref['rotate'])
            or len(table['offsets']) != item['links']+1):
        raise ValueError('input, solver or seed mismatch')
    p = table['offsets']
    taps = table['taps'].copy()
    gain, late, trust = gate(x['rx'], x['route'], taps, p, table['support'])
    taps[:, :2] *= gain[:, None]
    active = gain > 0
    counts = np.add.reduceat(active.astype(int), p[:-1])
    dest = out/str(arm[0])/f
    with dest.open('xb') as stream:
        np.savez_compressed(stream, source=sig, seed=arm[0], seeds=arm,
                            taps=taps[active], offsets=np.r_[0, np.cumsum(counts)],
                            through=table['through'], carrier=ref['carrier'], rotate=ref['rotate'],
                            quality=ref['quality'], rays=200000, repeats=len(arm),
                            batch=ref['batch'], faces=ref['faces'])
    return dict(task=item['task'], arm=int(arm[0]), links=len(counts), active=int(active.sum()),
                single=int((counts == 1).sum()), late=int(late.sum()), matched=int(trust.sum()),
                cache_sha256=digest(cache), output_sha256=digest(dest))


def run(joint, fit, out):
    manifest = joint/'inputs/manifest.json'
    if digest(manifest) != PILOT:
        raise ValueError('unexpected pilot manifest')
    tasks = json.loads(manifest.read_text())['pilot']
    if len(tasks) != 10 or sum(t['links'] for t in tasks) != 7205:
        raise ValueError('wrong coverage')
    rows = []
    for arm in CONFIRM[0].T:
        (out/str(arm[0])).mkdir(parents=True)
        for item in tasks:
            rows.append(render(item, joint, fit, arm, out))
            print(arm[0], item['task'], rows[-1]['matched'], flush=True)
    with (out/'continuity.json').open('x') as fp:
        json.dump(dict(pilot=PILOT, rows=rows), fp, indent=2, allow_nan=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('joint', 'fit', 'out'):
        parser.add_argument(name, type=Path)
    opts = parser.parse_args()
    run(opts.joint, opts.fit, opts.out)
