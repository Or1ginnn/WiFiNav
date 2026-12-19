"""Radio validation on pre-existing, map-only branches. No episode metrics in site choice."""
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree
import wifinav_expand as screen
import wifinav_swap25 as sim
from wifinav_grid2 import load, checked, digest, write, commit
from wifinav_recovery import score

PILOT = '264ccaaf606427940c21ae965504e078b0386aea71c07004b83d94d27bc27708'


def measure(p, ix, line, db, mask):
    q = p[line]
    d = np.linalg.norm(np.diff(q, axis=0), axis=1)
    # Evaluate both sides of uncertainty. Use midpoints only in this 10 cm screen.
    ds = .5*(np.r_[0,d]+np.r_[d,0])
    points = np.vstack((q[:1], .5*(q[:-1]+q[1:]), q[-1:]))
    return score((points[:,::2], ix[line], ds), db, mask)


def tally(panel, rx, db, mask):
    p = np.array(panel['nodes'])
    dist, ix = cKDTree(rx[:,::2]).query(p[:,::2])
    assert dist.max() <= .025001 and len(set(ix)) == len(p)
    rows = {}
    for n, row in enumerate(panel['rows']):
        alts = [t for t in row['choices'] if t['islands'] and t['gap'] >= 1
                and t['length'] > row['base']['length']+1e-7]
        if not alts:
            continue
        a = measure(p, ix, row['base']['ids'], db, mask)
        b = [measure(p, ix, t['ids'], db, mask) for t in alts]
        rows[str(n)] = dict(near=a, other=b)
    return rows


def gain(row):
    return row['near']['low'] > 2.05 and any(b['high'] <= 1.95 for b in row['other'])


def contrast(a, b):
    assert a.keys() == b.keys()
    def usable(row):
        return any(x['high'] <= 1.95 for x in [row['near'], *row['other']])
    def blocked(row):
        return all(x['low'] > 2.05 for x in [row['near'], *row['other']])
    # Newly contrasting pairs must have evidence that the original near path worked.
    new = [i for i in a if a[i]['near']['high'] <= 1.95 and gain(b[i])]
    lost = [i for i in a if gain(a[i]) and not gain(b[i])]
    risk = [i for i in a if usable(a[i]) and blocked(b[i])]
    return dict(n=len(a), new=new, lost=lost, risk=risk, net=len(new)-len(lost),
                uncertain=sum(not usable(r) and not blocked(r) for r in b.values()))


def nominate(results):
    # Demand replicated, conservative route contrast and penalize loss of service.
    def quality(j):
        rounds = results[j]['comparison']
        net = [r['net'] for r in rounds]
        return (min(net), sum(net)-sum(len(r['risk']) for r in rounds),
                -sum(r['uncertain'] for r in rounds), -j)
    return max((j for j in range(1,len(results)) if min(quality(j)[:2]) > 0),
               key=quality, default=0)


def review(root, out):
    from concurrent.futures import ProcessPoolExecutor
    src = root/'fresh'
    m = load(checked(src/'plan.json', PILOT))
    checked(root/'geo/manifest.json',m['geo'])
    checked(Path(screen.__file__), m['setup'])
    checked(Path(screen.rt.__file__), m['code'])
    out.mkdir()
    files = {}
    keys = sorted({j['key'] for j in m['jobs']})
    with ProcessPoolExecutor(8) as pool:
        files = dict(pool.map(floor, [(root,out,k) for k in keys]))
    write(out/'manifest.json', dict(commit=commit(), code=digest(Path(__file__)),
          pilot=PILOT, files=files))
    print('screen', digest(out/'manifest.json'))


def floor(args):
    root,out,k = args
    src = root/'fresh'
    m = load(checked(src/'plan.json', PILOT))
    rx = screen.rt.read(root/'geo', k)[1]['rx']
    rounds = list(screen.reads(k))
    records = []
    for i, job in enumerate(m['jobs']):
        if job['key'] != k:
            continue
        path = src/str(i)
        meta = load(path/'done.json')
        assert (meta['plan'],meta['job'],meta['site']) == (PILOT,i,job['site'])
        assert job['j'] == len(records) and meta['n'] == job['n'] == len(rx)
        with np.load(checked(path/'signals.npz',meta['sha'])) as z:
            assert np.array_equal(z['used'],np.arange(len(rx)))
            mask = z['mask'] | ~np.isfinite(z['clean'])
            # Placeholder is always masked and bounded both as weak and as good.
            db = np.where(mask,-75.,z['clean'])
        rows = [tally(panel,rx,db,mask) for panel in rounds]
        if not records:
            baseline = rows
        records.append(dict(site=job['site'], receipt=digest(path/'done.json'),
            comparison=[contrast(x,y) for x,y in zip(baseline,rows)], rows=rows))
    j = nominate(records)
    d = out/(k+'.json')
    write(d, dict(key=k, pilot=PILOT, records=records, choice=j))
    print(k, j, [[(v['net'], len(v['risk'])) for v in r['comparison']] for r in records[1:]],flush=True)
    return k,digest(d)


def proposals(pilot, report, pin):
    plan = load(checked(pilot/'fresh/plan.json',PILOT))
    m = load(checked(report/'manifest.json',pin))
    assert m['pilot'] == PILOT and m['code'] == digest(Path(__file__))
    grid,_ = sim.sources()
    assert set(m['files']) == {j['key'] for j in plan['jobs']}
    for k,h in m['files'].items():
        r = load(checked(report/(k+'.json'),h))
        assert r['key'] == k and r['choice'] == nominate(r['records'])
        j = r['choice']
        if not j:
            continue
        points = plan['review'][k]['points']
        old, site = points[0], points[j]
        assert not site['failed'] and site['distance'] >= 1.29999
        assert r['records'][j]['site'] == dict(index=site['rank']-1,xyz=site['xyz'])
        rec = grid[k]
        job = dict(key=k,source=h,prior=old,site=site,n=rec['n'],grid=rec['grid'],
                   geometry=rec['sha'],rows=rec['rows'])
        sim.inputs(job,grid)
        yield job


def freeze(root, out, pin):
    batch = sorted(proposals(root/'screen01',root/'review01',pin), key=lambda x:(-x['n'],x['key']))
    assert batch and not {v['key'] for v in batch}.intersection(j['key'] for j in sim.jobs())
    checked(sim.PRE/'base01/manifest.json',sim.ORIGINAL)
    out.mkdir()
    write(out/'plan.json',dict(commit=commit(), code=digest(Path(sim.__file__)), original=sim.ORIGINAL,
          source=sim.PIN, pilot=PILOT, review=pin, jobs=batch, spec=sim.SPEC, scope='independent trial',
          block=1024, grouping='pair', through='fp64 validity retry', aspiration=500))
    print(digest(out/'plan.json'),[(v['key'],v['site']['rank'],v['n'],len(v['rows'])) for v in batch])


if __name__ == '__main__':
    cmd,a,b,*rest = sys.argv[1:]
    {'review':review,'freeze':freeze}[cmd](Path(a), Path(b), *rest)
