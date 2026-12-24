"""Measure high narrow bands in the ten displayed fine fields. No plotting or smoothing."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3

import numpy as np
from scipy.ndimage import find_objects, label

import wifinav_ap47 as a


def measure(db, u, rx):
    xy = rx[:, ::2]
    x, z = np.rint((xy-xy.min(axis=0))/.02).astype(int).T+2
    arr = np.full((x.max()+3, z.max()+3), np.nan)
    arr[x, z] = np.where(u, np.nan, db)
    assert np.isfinite(arr).sum() == (~u).sum()
    m = np.zeros_like(db, bool)
    stats = []
    for r in (1, 2):
        for dx, dz in ((1,0), (0,1)):
            side = []
            for sign in (-1,1):
                vals = np.array([arr[x+sign*dx*k, z+sign*dz*k] for k in range(1, r+1)])
                side.append(np.where(np.isfinite(vals).all(axis=0), vals[-1], np.nan))
            worst = np.maximum(*side)
            m |= (~u) & (db >= -75) & (worst < -75) & (db-worst >= 10)
        mask = np.zeros_like(arr, bool)
        mask[x, z] = m
        labels, count = label(mask, np.ones((3, 3)))
        spans = [max(s.stop-s.start-1 for s in area) for area in find_objects(labels)]
        stats.append(dict(centers=int(m.sum()), max_span_m=max(spans, default=0)*.02,
                          spans_20cm=sum(s >= 10 for s in spans), spans_50cm=sum(s >= 25 for s in spans)))
    return dict(resolved=int((~u).sum()), within_2cm=stats[0], within_4cm=stats[1])


def scan(cases):
    grid = a.h.sources()[0]
    out = {}
    for i, name in cases:
        root = a.directory(i)
        report = a.verified(root)
        v = report['rows'][name]['safe']
        key = name.split(':')[0]+'.'+str(v['ap'])
        data = a.h.pool.Signals.__new__(a.h.pool.Signals)
        data.p, data.pin = a.frozen(root, a.read(root)), report['fine']
        data.rxdir, data.fields = a.h.BASE/'grids', {}
        with closing(sqlite3.connect((root/'fine/blocks.sqlite').as_uri()+'?mode=ro', uri=True)) as conn:
            data.conn = conn
            db, u = data.field(key)
        assert sha256(db.tobytes()+u.tobytes()).hexdigest() == report['fields'][key]
        _, _, rx = a.h.trial.inputs(data.rxdir, data.p['jobs'][key], grid)
        out[name] = measure(db, u, rx)
    print(json.dumps(out, allow_nan=False))


if __name__ == '__main__':
    from wifinav_ap47_gallery import CASES
    scan(CASES)
