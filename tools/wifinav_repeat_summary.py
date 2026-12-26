"""Aggregate paired offline estimates. Treat the ten tasks as resampling units."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_csi_repeat import CONFIRM, PILOT, SEEDS


def key(r):
    return r['task'], r['ap'], r['leg']


def paired(base, other):
    if (len(base) != 30 or len({key(r) for r in base}) != len(base)
            or list(map(key, base)) != list(map(key, other))):
        raise ValueError('not a paired location test')
    a, b = (np.asarray([r['errors'] for r in rows]) for rows in [base, other])
    if a.shape != b.shape or not np.isfinite([a, b]).all() or np.min([a, b]) < 0:
        raise ValueError('invalid distances')
    names = np.asarray([r['task'] for r in base])
    tasks = sorted(set(names))
    if len(tasks) != 10:
        raise ValueError('incomplete task coverage')
    # Different tasks have different numbers of APs. Retain both legs, all APs
    # and every seed in a sampled task. Fixed ordering for paired comparisons.
    groups = [np.flatnonzero(names == name) for name in tasks]
    sample = np.random.default_rng(5210).integers(0, len(tasks), size=(4000, len(tasks)))
    diff = []
    for batch in sample:
        take = np.concatenate([groups[i] for i in batch])
        diff.append(np.diff(np.median([a[take], b[take]], axis=(1, 2)))[0])
    eps = 1e-6
    return dict(n=int(b.size), median_m=float(np.median(b)), p90_m=float(np.percentile(b, 90)),
                mean_m=float(b.mean()), within2=int((b <= 2).sum()), above10=int((b > 10).sum()),
                improved=int((b < a-eps).sum()), worse=int((b > a+eps).sum()),
                median_delta_m=float(np.median(b)-np.median(a)),
                paired_task_bootstrap_95_m=np.percentile(diff, [2.5, 97.5]).tolist(),
                per_task={name: [float(np.median(a[idx])), float(np.median(b[idx]))]
                          for name, idx in zip(tasks, groups)})


def run(folder):
    sources = {}
    def get(name, seeds):
        blob = (folder/(name+'.json')).read_bytes()
        sources[name] = hashlib.sha256(blob).hexdigest()
        q = json.loads(blob)
        if (q['pilot'] != PILOT or q['seeds'] != seeds.T.tolist()
                or q['half_m'] != 60 or q['location'] != 'early_robust'):
            raise ValueError('changed protocol')
        return q['modes']

    dev = []
    for idx, seeds in enumerate(SEEDS):
        modes = {}
        for stem in ('result', 'pairs', 'floor', 'delay'):
            for name, entry in get(stem+str(idx), seeds).items():
                if name in modes and modes[name]['routes'] != entry['routes']:
                    raise ValueError('control not replicated')
                modes[name] = entry
        dev.append(modes)
    final = get('confirm0', CONFIRM[0])
    def group(runs):
        def merge(name):
            records = runs[0][name]['routes']
            if any(list(map(key, r[name]['routes'])) != list(map(key, records)) for r in runs):
                raise ValueError('mismatched trials')
            return [dict(v, errors=[e for r in runs for e in r[name]['routes'][i]['errors']])
                    for i, v in enumerate(records)]
        names = set.intersection(*(set(v) for v in runs))
        baseline = merge('single')
        return {k: paired(baseline, merge(k)) for k in sorted(names)}
    return dict(source_sha256=sources, development=group(dev), replication=group([final]))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = run(args.folder)
    with args.output.open('x') as out:
        json.dump(result, out, indent=2, allow_nan=False)
