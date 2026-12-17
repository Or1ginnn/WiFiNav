"""Recount the Dec 17 Train pilot directly from archived field values and route segments.

No candidate selection, field changes or rerouting. The two extreme assignments bound
the counts. A shared missing cell can affect both routes, so an upper bound is not a win.
"""
from collections import Counter
from pathlib import Path
import json
import sys

import numpy as np
from scipy.spatial.distance import pdist

from wifinav_grid2 import ROOT, checked, load, commit
from wifinav_train_check import inputs, archived
from wifinav_train_pairs import COHORT, SITES


def longest(points, lengths, weak):
    """Enumerate weak pieces and inspect the complete intervening good stretches."""
    ids = np.flatnonzero(weak)
    if not len(ids):
        return 0.
    dist = np.r_[0., np.cumsum(lengths)]
    start = prev = ids[0]
    best = 0.
    for j in ids:
        if j > prev + 1 and dist[j] - dist[prev+1] >= .05 - 1e-10:
            if pdist(points[prev+1:j+1]).max() >= .05 - 1e-10:
                start = j
        best = max(best, dist[j+1] - dist[start])
        prev = j
    return best


def classify(z, groups, field):
    def interval(e):
        j = e['line']
        a, b = z['offset'][j:j+2]
        points = z['pts'][a+j:b+j+1]
        lengths = z['length'][a:b]
        v = field[z['ids'][a:b]]
        bad = v < -75
        lo = longest(points, lengths, bad)
        return lo, longest(points, lengths, bad | np.isnan(v)) if np.isnan(v).any() else lo

    counts = Counter(n=len(groups), change=0, gain=0, unknown=0, over=0)
    for group in groups:
        routes = [interval(e) for e in group]
        status = ('over' if min(v[0] for v in routes) > 2 + 1e-9 else
                  'unknown' if min(v[1] for v in routes) > 2 + 1e-9 else 'pass')
        counts[status] += 1
        low, high = routes[0]
        around = [v for e, v in zip(group[1:], routes[1:]) if e['islands']]
        if low > 2.05 and any(v[1] <= 1.95 for v in routes[1:]):
            counts['gain'] += 1
        if low > 2.05 and any(v[1] <= 1.95 for v in around):
            counts['change'] += 1
        elif high > 2.05 and any(v[0] <= 1.95 for v in around):
            counts['possible_' + status] += 1
    return counts


def verify(root):
    audit = load(checked(root/'tasks01/summary.json',
                 '85c975ecf023ddc94ef5a6516e211905fddf66372b9457a56cc802136356a435'))
    primary = load(checked(root/'assess01/summary.json', audit['assess']))
    dev = load(checked(root/'develop01/summary.json', COHORT))
    sites = load(checked(root/'sites.json', SITES))['sites']
    jobs = load(checked(root/'pair01/plan.json', primary['plan']))['jobs']
    result = dict(commit=commit())
    for scope, group in [('develop01', dev), ('assess01', primary)]:
        totals = {k: Counter() for k in ('a','b')}
        evidence = {}
        pairs = positions = 0
        for key, r in group['results'].items():
            if scope == 'develop01' and not r['dev']:
                continue
            info, z = inputs(root, key)
            rows = load(checked(root/scope/(key+'.json'), audit['files'][key]))['probes']
            fields = []
            if scope == 'develop01':
                for site in sites[key]['points']:
                    db, mask = archived(key, site, z)
                    fields.append(np.where(mask, np.nan, db))
            elif r['active']:
                for i, job in enumerate(jobs):
                    if job['key'] != key:
                        continue
                    assert job['j'] == len(fields) and job['site'] == sites[key]['points'][job['j']]
                    path = root/'pair01'/str(i)
                    meta = load(checked(path/'done.json', primary['files'][str(i)]))
                    db = np.full(len(z['rx']), np.nan)
                    with np.load(checked(path/'signals.npz', meta['sha'])) as data:
                        assert np.array_equal(data['used'], np.unique(z['ids']))
                        db[data['used']] = data['db']
                    fields.append(db)
            else:
                with np.load(checked(ROOT/info['radio'], info['radio_sha'])) as f:
                    fields.append(f['clean'])
            assert len(fields) == len(rows)
            for index, field in enumerate(fields):
                computed = classify(z, info['probes'], field)
                assert all(computed[k] == rows[index][k] for k in ('n','change','gain','over','unknown'))
                positions += 1
                pairs += computed['n']
            for name, index in [('a', 0), ('b', r['picked'])]:
                computed = classify(z, [t['lines'] for t in info['rows']], fields[index])
                assert all(computed[k] == r[name][k] for k in ('n','change','gain','over','unknown'))
                totals[name].update(computed)
            if r.get('active'):
                orig = rows[0]
                more = [j for j,x in enumerate(rows) if x['change'] > orig['change'] and x['groups'] >= orig['groups']]
                both = [j for j in more if rows[j]['over'] <= orig['over'] and rows[j]['unknown'] <= orig['unknown']]
                robust = [j for j in both if rows[j]['over'] + rows[j]['unknown'] <= orig['over']]
                evidence[key] = dict(more=more, both=both, robust=robust)
        result[scope] = dict(tasks=totals, positions=positions, pairs=pairs, evidence=evidence)
    return result


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled')
    print(json.dumps(verify(Path(sys.argv[1])), sort_keys=True))
