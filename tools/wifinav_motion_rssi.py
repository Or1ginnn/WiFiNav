"""Paired, ground-truth-free localization on observed poses, phase and packet RSSI."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
from pathlib import Path

import numpy as np
from wifinav_ap_phase_pilot import C, RADIO, describe, expected, square

# All estimates search the same +/-60 m area. Floor variants separately require
# the walkable floor extents, without any AP site list or reference radio map.
NAMES = ('phase', 'range_prior', 'reweight', 'prior_reweight', 'fusion',
         'narrow', 'narrow_prior', 'narrow_rssi', 'joint',
         'floor_phase', 'floor_fusion', 'floor_joint')
HALF = 60.
FS1 = 20*np.log10(4*np.pi*RADIO['center_hz']/C)
SCALE = 1.-np.cos(np.deg2rad(30.))
TIGHT = 1.-np.cos(np.deg2rad(10.))
INNER = square(15., .30)
FAR = square(HALF, 1.5)
GRID = np.vstack((INNER, FAR[(abs(FAR) > 15.+1e-8).any(axis=1)]))


def pool(xy, arc, db):
    """Pool measured power in linear units over 20 cm. Relative weights within a leg."""
    if (len(db) != len(xy) or len(db) != len(arc) or len(xy) == 0 or
            np.any(np.diff(arc) < 0) or not np.isfinite(db).all()):
        raise ValueError('invalid observation order or RSSI')
    ptr = np.r_[0, 1+np.flatnonzero(np.diff(np.floor((arc-arc[0])/.20)))]
    lengths = np.diff(np.r_[ptr, len(xy)])
    pos = np.add.reduceat(xy, ptr, axis=0)/lengths[:, None]
    levels = 10*np.log10(np.add.reduceat(10.**(db/10.), ptr)/lengths)
    quality = .25+.75*np.clip(1.+(levels-np.percentile(levels, 90))/20., 0., 1.)
    weights = np.repeat(quality, lengths)
    return pos, levels, weights/weights.sum()


def objective(points, xy, yaw, phase, blocks, bounds=None):
    """Independent score terms. No AP power, IDs, tx positions, or true delays."""
    center = xy.mean(axis=0)
    pos, db, weights = blocks
    strong = db >= np.percentile(db, 80)
    near, high = pos[strong], db[strong]
    vals = []
    for i in range(0, len(points), 384):
        g = points[i:i+384]
        u = expected(xy, yaw, g)
        sim = np.cos(u)*phase.real + np.sin(u)*phase.imag
        match = SCALE/(SCALE+1.-sim)
        plain = match.mean(axis=1)
        weighted = match @ weights
        # Weak heavy-tailed preference; does not impose a maximum building size.
        cost = .045*np.log1p(np.sum((g-center)**2, axis=1)/100.)
        # One-sided plausibility check. Unknown transmitter, assumed upper
        # power 21 dBm. A weak packet is compatible with nearby obstruction.
        d2 = ((g[:, 0, None]-near[:, 0])**2+(g[:, 1, None]-near[:, 1])**2+1.)
        excess = np.maximum(0., high+FS1+10*np.log10(d2)-21.)
        penalty = .2*np.minimum((excess/8.)**2, 2.).mean(axis=1)
        combined = weighted-cost-penalty
        # Outlier-resistant angular likelihood. Ten degrees at half weight.
        tight = TIGHT/(TIGHT+1.-sim)
        bare = tight.mean(axis=1)
        confidence = tight @ weights
        gentle = (.020/.045)*cost
        joint = confidence-gentle-penalty
        terms = [plain, plain-cost, weighted, weighted-cost, combined,
                 bare, bare-gentle, confidence, joint]
        if bounds is not None:
            ok = np.all((g >= bounds[0]-.30) & (g <= bounds[1]+.30), axis=1)
            terms.extend(np.where(ok, a, -np.inf) for a in (plain, combined, joint))
        vals.append(np.stack(terms, axis=1))
    return np.vstack(vals)


def solve(xy, yaw, phase, arc, db, bounds=None):
    if not (len(yaw) == len(xy) == len(phase) and np.isfinite(xy).all() and
            np.isfinite(yaw).all() and np.allclose(abs(phase), 1., rtol=0, atol=1e-6)):
        raise ValueError('invalid phase or pose')
    center = xy.mean(axis=0)
    fn = partial(objective, xy=xy, yaw=yaw, phase=phase, blocks=pool(xy, arc, db),
                 bounds=bounds)
    grid = GRID+center
    scores = fn(grid)
    if not np.isfinite(scores.max(axis=0)).all():
        raise ValueError('no feasible hypothesis')
    best = []
    cache = {}
    for col, start in enumerate(grid[scores.argmax(axis=0)]):
        point = start
        for size, step in [(1.50, .30), (.30, .05)]:
            if size > 1. and not np.any(abs(point-center) > 15.+1e-8):
                continue
            key = (size, *point)
            if key not in cache:
                local = point+square(size, step)
                local = local[np.all(abs(local-center) <= HALF+1e-8, axis=1)]
                cache[key] = local, fn(local)
            local, tables = cache[key]
            point = local[tables[:, col].argmax()]
        best.append(point)
    return np.stack(best)


def one(path, prefix=1.):
    with np.load(path) as f:
        data = dict(f)
    rows = []
    for j, valid in enumerate(data['valid'].T):
        for leg in np.unique(data['route']):
            ids = np.flatnonzero((data['route'] == leg) & valid)
            ids = ids[:max(1, int(np.ceil(prefix*len(ids))))]
            x, yaw, arc = (data[k][ids] for k in ('xy', 'yaw', 's'))
            db = data['rssi'][ids, j]
            ph = data['phase'][ids, j, 1]
            p = solve(x, yaw, ph, arc, db, data['bounds'])
            truth = data['truth'][j]
            center = x.mean(axis=0)
            error = np.linalg.norm(p-truth, axis=1)
            outside = bool(np.any(truth < data['bounds'][0]-.3) or
                           np.any(truth > data['bounds'][1]+.3))
            rows.append(dict(task=str(data['task']), seed=int(data['seed']), mode=str(data['mode']),
                split=str(data['split']), ap=j, route=int(leg), n=len(ids), error=error.tolist(),
                center_dist=float(np.linalg.norm(truth-center)), out_of_floor=outside,
                arc_m=float(arc[-1]-arc[0]), displacement_m=float(np.linalg.norm(x[0]-x[-1])),
                edge=(abs(p-center)>=HALF-1e-7).any(axis=1).tolist(),
                rssi_dbm=np.percentile(db, [10, 50, 90]).tolist(),
                offsets=(p-center).tolist(), true_offset=(truth-center).tolist()))
    return rows


def summary(rows):
    err = np.array([r['error'] for r in rows])
    edge = np.array([r['edge'] for r in rows])
    return {k: dict(**describe(v), above10=int((v>10.).sum()), above50=int((v>50.).sum()),
             edge=int(edge[:, j].sum()), better=int((v<err[:, 0]-1.e-6).sum()),
             worse=int((v>err[:, 0]+1.e-6).sum())) for j,(k,v) in enumerate(zip(NAMES, err.T))}


def verify(rows, ref):
    baseline = json.loads(ref.read_bytes())
    if 'modes' in baseline:
        prev = {(r['task'], r['ap'], r['leg'], s, k): r['errors'][i]
                for k, entry in baseline['modes'].items() for r in entry['routes']
                for i,s in enumerate([1702, 1803])}
        keys = [(r['task'],r['ap'],r['route'],r['seed'],r['mode']) for r in rows]
        if len(rows) != 180 or len(set(keys)) != 180:
            raise ValueError('wrong pilot length')
    else:
        prev = {(r['task'], j): v[3] for r in baseline['tasks']
                for j, v in enumerate(r['error_m'])}
        keys = [(r['task'], r['ap']) for r in rows]
        if len(rows)!=1847 or set(keys)!=set(prev) or sum(r['n'] for r in rows)!=534665:
            raise ValueError('wrong full data')
    np.testing.assert_allclose([r['error'][0] for r in rows], [prev[k] for k in keys],
                               atol=1e-7, rtol=0.)


def run(args):
    files = sorted(args.source.glob('*.npz'))
    if not files or not 0. < args.prefix <= 1.:
        raise ValueError('empty dataset or prefix')
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as workers:
        for i, batch in enumerate(workers.map(partial(one, prefix=args.prefix), files), 1):
            rows.extend(batch)
            if i%100 == 0:
                print(i, flush=True)
    if args.ref:
        if args.prefix != 1.:
            raise ValueError('full trajectory expected for replay check')
        verify(rows, args.ref)
    scores = {k:summary([r for r in rows if r['mode']==k]) for k in sorted(set(r['mode'] for r in rows))}
    report = dict(methods=NAMES, prefix=args.prefix, checked=bool(args.ref), summary=scores, rows=rows)
    with args.dest.open('x') as file:
        json.dump(report, file, allow_nan=False)
    for k, v in scores.items():
        print(k, {name: [round(r['median_m'],3),round(r['p90_m'],3),r['above10']] for name,r in v.items()})


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('source', 'dest'):
        p.add_argument(key, type=Path)
    p.add_argument('--ref', type=Path)
    p.add_argument('--workers', type=int, default=5)
    p.add_argument('--prefix', type=float, default=1.)
    run(p.parse_args())
