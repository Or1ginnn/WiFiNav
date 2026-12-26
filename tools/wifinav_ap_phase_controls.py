"""Check whether trajectory geometry or the peak CSI-power stop already localizes APs."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_ap_phase_eval import jobs
from wifinav_ap_phase_pilot import describe
from wifinav_ap_phase_power import blocks


def control(job):
    root, split, row, _ = job
    f = root/'packets'/(row['task'].replace(':', '_')+'.npz')
    if hashlib.sha256(f.read_bytes()).hexdigest() != row['packets']:
        raise ValueError('bad packet')
    with np.load(f) as packet:
        valid, xy, h, s = [packet[k] for k in ('valid', 'rx', 'csi', 's')]
        xy = xy[:, [0, 2]]
        estimates = []
        for j, mask in enumerate(valid.T):
            xy_b, db = blocks(xy[mask], h[mask, j, :, 0].astype(complex), s[mask])
            estimates.append([xy[mask].mean(axis=0), xy_b[db.argmax()]])
        d = np.linalg.norm(np.asarray(estimates)-packet['tx'][:, None, [0, 2]], axis=2)
    return dict(task=row['task'], split=split, error_m=d.tolist())


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for k in ('val', 'train', 'output'):
        p.add_argument(k, type=Path)
    args = p.parse_args()
    todo = list(jobs(args.val, 'val', 60))+list(jobs(args.train, 'train', 60))
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(control, todo, chunksize=3))
    summary = {}
    for group in ('all', 'val', 'train'):
        errors = np.vstack([r['error_m'] for r in rows if group == 'all' or group == r['split']])
        summary[group] = dict(center=describe(errors[:, 0]), peak=describe(errors[:, 1]))
    print(summary['all'])
    args.output.write_text(json.dumps(dict(summary=summary, tasks=rows), allow_nan=False)+'\n')
