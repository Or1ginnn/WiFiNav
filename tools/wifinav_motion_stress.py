"""Offline perturbations in observed units. Synthetic stress tests, no device calibration."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path

import numpy as np

from wifinav_motion_rssi import NAMES, solve, summary


def observe(q, ap, mask, bias, shift):
    # Constant phase bias can be applied after shared-peak selection because
    # rotating one RX chain does not affect the peak power or chosen delay.
    xy, yaw, arc = (q[k][mask] for k in ('xy', 'yaw', 's'))
    z = q['phase'][mask, ap, 1]*np.exp(1j*np.deg2rad(bias))
    db = q['rssi'][mask, ap].copy()
    if shift == 'unaligned':
        db -= q['correction'].reshape(q['rssi'].shape)[mask, ap]
    else:
        db += float(shift)
    return solve(xy, yaw, z, arc, db, q['bounds'])


CASES = ((0, 0), (10, 0), (-10, 0), (0, 'unaligned'), (0, 3), (0, -3))


def evaluate(path):
    with np.load(path) as src:
        q = dict(src)
    if str(q['mode']) != 'late_field':
        raise ValueError('wrong pilot')
    results = []
    for j, valid in enumerate(q['valid'].T):
        for route in (0, 1):
            m = valid & (q['route'] == route)
            for bias, shift in CASES:
                p = observe(q, j, m, bias, shift)
                d = np.linalg.norm(p-q['truth'][j], axis=1)
                c = q['xy'][m].mean(axis=0)
                results.append(dict(task=str(q['task']), ap=j, route=route, seed=int(q['seed']),
                                    error=d.tolist(), edge=(abs(p-c)>=60-1e-7).any(axis=1).tolist(),
                                    variant=f'{bias}_{shift}'))
    return results


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pilot', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    with ProcessPoolExecutor(max_workers=4) as pool:
        rows = sum(pool.map(evaluate, sorted(args.pilot.glob('*_late_field_*.npz'))), [])
    if len(rows) != len(CASES)*60:
        raise ValueError('missing cases')
    report = {k: summary([r for r in rows if r['variant']==k])
              for k in sorted(set(r['variant'] for r in rows))}
    with args.out.open('x') as f:
        json.dump(dict(methods=NAMES, summary=report, rows=rows), f, allow_nan=False)
    print({k: v['joint'] for k, v in report.items()})
