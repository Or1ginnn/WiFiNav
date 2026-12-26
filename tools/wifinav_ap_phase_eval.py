"""Read-only AP recovery diagnostic on the project 944+56 frozen paths."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_ap_phase_pilot import BINS, HALF, METHODS, RADIO, describe, locate, phases

MANIFESTS = {
    'val': 'e98131ebce650d6d36dacfcffb3e9f098eb9231693dc60f176a957005cede823',
    'train': 'f5d184727bdb6f4d820f11856be8550c93a2a463f99067313314c6e31be08508',
}


def jobs(root, label, half):
    raw = (root/'final.json').read_bytes()
    d = json.loads(raw)
    if hashlib.sha256(raw).hexdigest() != MANIFESTS[label] or not d['summary']['complete']:
        raise ValueError('wrong validation data')
    for item in d['rows']:
        yield root, label, item, half


def evaluate(job):
    root, label, item, half = job
    key = item['task']
    file = root/'packets'/(key.replace(':', '_')+'.npz')
    if hashlib.sha256(file.read_bytes()).hexdigest() != item['packets']:
        raise ValueError(f'changed packet file {key}')
    with np.load(file) as z:
        if (z['task'] != key or json.loads(str(z['profile'])) != RADIO
                or not np.array_equal(z['bins'], BINS)
                or z['trace_seed'] != 86 or z['rotated']):
            raise ValueError(f'wrong configuration {key}')
        rx, yaw, valid, csi = (z[k] for k in ['rx', 'baseline_yaw', 'valid', 'csi'])
        if valid.sum() != item['counts']['usable']:
            raise ValueError('link count mismatch')
        estimates = []
        for j in range(valid.shape[1]):
            m = valid[:, j]
            if not m.any():
                raise ValueError('no usable samples')
            xy = rx[m][:, [0, 2]]*[1, -1]
            # Use only the pose proxy and the two complex observations.
            obs = phases(csi[m, j, :, 0].astype(complex))
            estimates.append(locate(xy, yaw[m], obs, half))
        est = np.stack(estimates)
        truth = z['tx'][:, [0, 2]]*[1, -1]
        error = np.linalg.norm(est-truth[:, None], axis=-1)
        centers = np.array([rx[mask][:, [0, 2]].mean(axis=0)*[1, -1] for mask in valid.T])
        return dict(task=key, split=label, links=int(valid.sum()), error_m=error.tolist(),
                    outside=int((abs(truth-centers) > half).any(axis=1).sum()),
                    on_edge=(abs(est-centers[:, None]) >= half-1e-7).any(axis=2).sum(axis=0).tolist())


def summarize(rows):
    errors = np.vstack([r['error_m'] for r in rows])
    agg = np.array([np.mean(r['error_m'], axis=0) for r in rows])
    methods = {}
    for j, name in enumerate(METHODS):
        d = errors[:, j]-errors[:, 0]
        methods[name] = dict(**describe(errors[:, j]),
            improved=int((d < -1e-6).sum()), worse=int((d > 1e-6).sum()),
            edge=sum(r['on_edge'][j] for r in rows),
            task_median_m=float(np.median(agg[:, j])),
            tasks_improved=int((agg[:, j] < agg[:, 0]-1e-6).sum()),
            tasks_worse=int((agg[:, j] > agg[:, 0]+1e-6).sum()))
    return dict(tasks=len(rows), links=sum(r['links'] for r in rows),
                outside=sum(r['outside'] for r in rows), methods=methods)


def run(val, train, out, workers, half):
    todo = list(jobs(val, 'val', half)) + list(jobs(train, 'train', half))
    if len(todo) != 1000 or len({job[2]['task'] for job in todo}) != len(todo):
        raise ValueError('unexpected task set')
    rows = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for r in pool.map(evaluate, todo, chunksize=2):
            rows.append(r)
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    groups = {label: summarize([r for r in rows if r['split'] == label]) for label in MANIFESTS}
    groups['all'] = summarize(rows)
    if groups['all']['links'] != 534665:
        raise ValueError('incomplete validation')
    payload = dict(manifests=MANIFESTS, half_m=half, methods=METHODS, summary=groups, tasks=rows)
    out.write_text(json.dumps(payload, allow_nan=False)+'\n')
    print(json.dumps(groups['all'], indent=2))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ('val', 'train', 'out'):
        cli.add_argument(key, type=Path)
    cli.add_argument('--workers', type=int, default=2)
    cli.add_argument('--half', type=int, choices=(15, 60), default=int(HALF))
    run(**vars(cli.parse_args()))
