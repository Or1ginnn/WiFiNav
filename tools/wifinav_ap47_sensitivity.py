"""Read-only AP47 stress test. Replay the frozen route pairs on CPU, never replan."""
import collections
from contextlib import closing
from hashlib import sha256
import itertools
import json
import sqlite3
import sys

import numpy as np
from scipy.spatial import cKDTree

import wifinav_ap47 as a
from wifinav_detour import ROOT
import wifinav_recovery as rec
from wifinav_spatial import pieces
from wifinav_trade_tasks import attach

WAVES = (8, 9, 6, 0, 1, 2, 4, 5, 7)
FOCUS = 'QaLdnwvtxbs.L1:16'
OFFSETS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def neighbors(rx):
    xz = rx[:, ::2]
    origin = xz.min(axis=0)
    ij = np.rint((xz-origin)/.02).astype(int)
    assert np.max(np.abs(xz-origin-.02*ij)) < 1e-6
    x, z = (ij+1).T
    ids = np.full((x.max()+2, z.max()+2), -1, dtype=int)
    ids[x, z] = np.arange(len(x))
    assert np.count_nonzero(ids >= 0) == len(rx)
    return np.stack([ids[x+dx, z+dz] for dx, dz in OFFSETS], axis=1)


def replay(coords, tree, db, u, near, r, detail=False):
    xy, ix, d = pieces(coords, tree)
    v = db[ix]
    assert not u[ix].any() and np.isfinite(v).all()
    # Keep incomplete stencils unchanged. These perturbations concern the field
    # assignment only. No claim that a translated path is collision-free.
    adj = near[ix]
    valid = ((adj >= 0) & ~u[adj]).all(axis=1)
    cross = np.column_stack((v, db[adj]))
    cross[~valid] = v[~valid, None]
    median = np.median(cross, axis=1)

    def trial(vals, reset=.05):
        assert rec.RESET == .05-1e-10
        try:
            rec.RESET = reset-1e-10
            bad = vals < -75
            return [float(d[bad].sum()), float(rec.peak(xy, bad, d))]
        finally:
            rec.RESET = .05-1e-10

    baseline = trial(v)
    for x, y in zip((d.sum(), *baseline, v.min()), (r['length'], r['exposed'], r['peak'], r['min_db'])):
        assert abs(x-y) < 1e-7, (x, y)
    assert (baseline[1] <= 2+rec.EPS) == (r['verdict'] == 'pass')
    tests = dict(raw=baseline, minus1=trial(v-1), plus1=trial(v+1),
                 reset10=trial(v, .10), reset20=trial(v, .20), median=trial(median))
    for col, key in enumerate(('xp', 'xm', 'zp', 'zm'), 1):
        tests[key] = trial(cross[:, col])
    tests.update(minus3=trial(v-3), plus3=trial(v+3))
    info = dict(length=float(d.sum()), interior=float(d[valid].sum()), scores=tests)
    if detail:
        meters = np.r_[0., np.cumsum(d)]
        spans = []
        for i, j in np.flatnonzero(np.diff(np.r_[False, v >= -75, False])).reshape(-1, 2):
            if meters[j]-meters[i] < .05-1e-9:
                continue
            masked = v.copy()
            masked[i:j] = -76
            peak = trial(masked)[1]
            if peak > 2+rec.EPS and peak > baseline[1]+rec.EPS:
                spans.append(dict(start=meters[i], stop=meters[j], low=v[i:j].min(), high=v[i:j].max(),
                                  cells=len(np.unique(ix[i:j])), peak=peak))
        info.update(critical=spans, meters=meters.tolist(), db=v.tolist(), xy=xy.tolist(),
                    cross=cross.tolist(), interior_mask=valid.tolist())
    return info


def lookup(name, r, heights, overlay, tree, db, u, near, focus):
    choices = [sorted(heights.get(tuple(q), set()) | overlay.get(tuple(q), set())) for q in r['points']]
    ambiguous = [i for i, yy in enumerate(choices) if len(yy) != 1]
    if ambiguous:
        print('ambiguous', name, [(i, choices[i]) for i in ambiguous][:10], len(ambiguous), file=sys.stderr)
    assert len(ambiguous) < 12 and all(choices)
    use = []
    for yy in itertools.product(*choices):
        p = np.column_stack((np.array(r['points'])[:, 0], yy, np.array(r['points'])[:, 1]))
        if abs(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()-r['length']) > 1.e-7:
            continue
        use.append(replay(p, tree, db, u, near, r, focus))
    assert use
    for equal in use[1:]:
        np.testing.assert_allclose(list(use[0]['scores'].values()),list(equal['scores'].values()),rtol=0,atol=1e-7)
    return use[0]


def audit(k, group, plan, report, refs, data, grid, fields):
    info = grid[k]
    floor = plan['floors'][k]
    fid = k.split('.')[1]
    g = a.load(a.checked(ROOT/info['geometry'], info['sha']))
    tasks = {str(t['source_row']): t for t in g['tasks'] if t['floor'] == fid}
    rx = np.load(a.checked(a.h.BASE/'grids'/(k+'.npy'), info['grid']))
    tree = cKDTree(rx[:, ::2])
    near = neighbors(rx)
    with np.load(a.checked(a.h.PRE/'base01'/(k+'.npz'), floor['graph'])) as z:
        nodes = z['p']
    heights = {}
    for x, y, zz in nodes[np.isfinite(nodes).all(axis=1)]:
        heights.setdefault((x, zz), set()).add(y)
    out = {}
    for ap, names in group.items():
        key = k+'.'+ap
        if ap == floor['anchor']:
            assert floor['base'] == fields[k]['sha']
            with np.load(a.checked(a.h.BASE/'fields'/(k+'.npz'), fields[k]['sha'])) as z:
                assert np.array_equal(rx, z['xyz'])
                db, u = z['clean'], z['uncertain']
            site = info['ap']
        else:
            job = data.p['jobs'][key]
            assert job['rx'] == info['grid'] and not data.p['cache']
            db, u = data.field(key)
            assert sha256(db.tobytes()+u.tobytes()).hexdigest() == report['fields'][key]
            site = job['site']['xyz']
        assert np.isfinite(db).all() and len(db) == len(rx)
        for n in names:
            pair = refs[n]
            assert pair['site']['xyz'] == site and pair['alt']['verdict'] == 'pass'
            task = tasks[n.split(':')[1]]
            # Only the native overlay nodes are needed. They are independent of
            # the base graph and its edges, whose heights were indexed above.
            extra, _, _ = attach(np.empty((0, 3)), np.empty((0, 2), int), np.asarray(task['native']))
            overlay = {}
            for x, y, zz in extra:
                overlay.setdefault((x, zz), set()).add(y)
            out[n] = dict(ap=ap, gap=report['rows'][n]['safe']['gap'])
            for arm in ('base', 'alt'):
                r = pair[arm]
                out[n][arm] = lookup(n, r, heights, overlay, tree, db, u, near, n == FOCUS)
        data.fields.clear()
    return out


def main():
    assert __debug__ and a.digest(a.ROOT/'inventory.json') == '0300d32c73599f0815bb68f386dde94762c99cf75e1cdd1b16fc0ba323db7a5f'
    grid, fields = a.h.sources()
    rows = {}
    pins = {}
    total = 0
    for i in WAVES:
        root = a.directory(i)
        plan = a.read(root)
        report = a.verified(root)
        pins[i] = a.digest(root/'report.json')
        refs = a.load(a.checked(root/'references.json', report['references']))
        selected = collections.defaultdict(lambda: collections.defaultdict(list))
        for n, pair in report['rows'].items():
            total += 1
            if pair['safe']['strict']:
                selected[n.split(':')[0]][str(pair['safe']['ap'])].append(n)
        data = a.h.pool.Signals.__new__(a.h.pool.Signals)
        data.p, data.pin = a.frozen(root, plan), report['fine']
        data.rxdir, data.fields = a.h.BASE/'grids', {}
        with closing(sqlite3.connect((root/'fine/blocks.sqlite').as_uri()+'?mode=ro', uri=True)) as conn:
            data.conn = conn
            for k, group in selected.items():
                recs = audit(k, group, plan, report, refs, data, grid, fields)
                assert rows.keys().isdisjoint(recs)
                rows.update(recs)
        print('wave', i, 'cumulative pairs', len(rows), file=sys.stderr)
    assert len(rows) == 453 and total == 805
    print(json.dumps(dict(reports=pins, total=total, rows=rows), separators=(',', ':'), allow_nan=False))


if __name__ == '__main__':
    main()
