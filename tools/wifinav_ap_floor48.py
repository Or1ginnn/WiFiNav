"""A paired development batch. Rank 48 alternatives plus an immutable floor anchor."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import math
import sqlite3
import sys

import numpy as np
import wifinav_ap_shared3 as shared
import wifinav_ap_holdout as h
from wifinav_grid2 import load, checked, digest
from wifinav_task_ap_local_check import same_field

CODE = Path(__file__)
PREV = shared.ROOT/'wifinav_ap_shared3_20261220_run01'
PINS = dict(inventory='a475a449c88dd46905c7012b3a4f3912f1695e9f1ca88d8d4e81487e3b729cee',
            screen='c26b77b2350f296a090e60c0c542afd6d6cdd2c5efefd923ee4426aa92f68baa',
            allocation='1b35db8f4e37e517041fb0f68556e7e3ec09bf35ed3004705df4375d1cbe5a00',
            fine='3404bb2998aef166e0738210fc0664b4a4e22d8a3f0308be44455d84a138dcfc')
RULE = dict(alternatives=48, total_limit=3, side_top=4, new_maps=4, preserve_prior_known=True,
            gap=.2, weak_saved=.5, grid=[.05,.02], near_db=h.pool.rank.NEAR_DB, release=False)


def previous(name):
    return load(checked(PREV/(name+'.json'), PINS[name]))


def spread(legal, included, cap=48):
    by = {str(a['rank']): a for a in legal}
    chosen = sorted(included, key=int)
    assert 0 < len(chosen) <= cap <= len(by) and set(chosen) <= by.keys()
    while len(chosen) < cap:
        def dist(s):
            return min(math.dist(by[s]['xyz'][::2], by[t]['xyz'][::2]) for t in chosen), -int(s)
        chosen.append(max(by.keys()-set(chosen), key=dist))
    return [by[s] for s in chosen]


def plan(root):
    inv = previous('inventory')
    audit = load(checked(h.PRE/'sites01/sites.json', h.SITES))['floors']
    nominations = load(checked(h.FULL/'nominate/nominations.json', h.FULL_PICK))
    assert nominations['sites'] == h.SITES
    grid = h.sources()[0]
    jobs, batch = {}, {}
    for k, a in inv.items():
        f = nominations['floors'][k]
        if f['candidate_count'] < RULE['alternatives'] or f['minimum_original_distance_m'] != 1.3:
            continue
        anchor = a['original']
        info, prior = grid[k], h.old(k)
        i = min(f['rows'], key=int)
        opts = [dict(site=s, arm=h.trial.arm_of(s)) for s in f['rows'][i]['sites']]
        legal = {}
        h.pool.sites(dict(floor=k,row=i,id=k+':'+i,options=opts), audit[k], f, set(), legal=legal)
        orig = opts[0]['site']
        assert str(orig['rank']) == anchor and orig['xyz'] == info['ap']
        sites = spread(legal.values(), set(a['sites'])-{anchor})
        assert len({h.location(o['xyz']) for o in sites+[orig]}) == 49
        g, finder, mesh = h.scene(info)
        fid = k.split('.')[1]
        assert mesh == prior['mesh'] and f['graph'] == prior['graph']
        y, tol = g['floors'][fid]['y'], g['config']['floor_tolerance_m']
        rx = a['sites'][anchor]['rx5']
        xyz = np.load(checked(h.pool.PILOT/'screen'/(k+'.npy'), rx))
        tree = h.cKDTree(xyz[:,::2])
        native = {str(t['source_row']):np.asarray(t['native']) for t in g['tasks'] if t['floor']==fid}
        with np.load(checked(h.PRE/'base01'/(k+'.npz'), prior['graph'])) as z:
            nodes, edges = z['p'], z['edges']
        lines = {}
        assert set(prior['rows']) == set(f['rows']) == set(native)
        for i in sorted(native, key=int):
            base = h.exact_reference(finder, y, tol, nodes, edges, native[i], prior['rows'][i]['base'])
            _, ix, d = h.pieces(base, tree)
            lines[i] = dict(xy=base[:,::2].tolist(), ids=ix.tolist(), meters=d.tolist())
        order = []
        for s in sites:
            assert not s['failed'] and s['distance'] >= 1.3
            num = str(s['rank'])
            if num in a['sites']:
                assert a['sites'][num]['xyz'] == s['xyz']
            key = k+'.'+num
            jobs[key] = dict(key=key, floor=k, site=s, prior=orig, n=len(xyz), geometry=info['sha'],
                             mesh=mesh, rx=rx, rows=sorted(lines,key=int))
            order.append(key)
        batch[k] = dict(anchor=anchor, order=order, lines=lines, n2=info['n'], rx2=info['grid'],
                        previous=sorted(a['sites'],key=int), capacity=len(legal))
        print('cohort', k, len(lines), len(legal), len(order), len(xyz), info['n'], flush=True)
    assert len(batch) == 2 and len(jobs) == 96 and sum(len(b['lines']) for b in batch.values()) == 22
    historic = load(checked(shared.DEV/'sparse/pool.json', shared.SPARSE))
    assert historic['spec'] == h.trial.radio.SPEC
    reuse = sorted(jobs.keys() & historic['jobs'].keys())
    assert all(same_field(jobs[key],historic['jobs'][key]) for key in reuse)
    cache = h.pool.historic({key:j for key,j in jobs.items() if key not in reuse})
    p = dict(driver=digest(CODE), rule=RULE, base=h.commit(), spec=h.trial.radio.SPEC,
             signals=digest(h.pool.CODE), proposals=h.FULL_PICK, model_revision=None,
             floors=batch, jobs=jobs, reuse=reuse, cache=cache, previous=PINS)
    (root/'screen').mkdir(exist_ok=True)
    pin = shared.save(root/'screen/pool.json', p)
    print('plan',pin,flush=True)


def protocol(root):
    p = load(root/'screen/pool.json')
    assert p['driver']==digest(CODE) and p['rule']==RULE and p['spec']==h.trial.radio.SPEC
    assert p['base']==h.commit()==shared.VERSION and p['signals']==digest(h.pool.CODE)
    assert p['previous']==PINS and __debug__
    return p


class Overlay(h.pool.Signals):
    """Merge old, checked readings with non-overlapping new blocks, read only for the old DB."""
    def __init__(self, root, p):
        super().__init__(root/'screen',p)
        self.grid = h.sources()[0]
        old = h.pool.Signals.__new__(h.pool.Signals)
        old.p = load(checked(shared.DEV/'sparse/pool.json',shared.SPARSE))
        old.fields, old.pin, old.rxdir = {}, shared.SPARSE, self.rxdir
        old.conn = sqlite3.connect('file:'+str(shared.DEV/'sparse/blocks.sqlite')+'?mode=ro',uri=True)
        self.old = old

    def field(self, key):
        if key not in self.fields and key in self.p['reuse']:
            original, marks = self.old.field(key)
            db, u = super().field(key)
            mask = np.isfinite(original)
            assert np.isnan(db[mask]).all()
            db[mask], u[mask] = original[mask], marks[mask]
        return super().field(key)

    def close(self):
        self.conn.close()
        self.old.conn.close()


def solve(cache, key):
    job = cache.p['jobs'][key]
    k = job['floor']
    ids = [k+':'+i for i in job['rows']]
    fields = h.solve_field(cache,key,ids)
    return {n.split(':')[1]:shared.compact(x) for n,x in fields['options'].items()},fields['field']


def replay(args):
    root, key = args
    cache = Overlay(root,protocol(root))
    try:
        rows, pin = solve(cache, key)
        return key, rows, pin
    finally:
        cache.close()


def cached(root):
    p = protocol(root)
    cache = Overlay(root,p)
    dense, need = [], {}
    for k,b in p['floors'].items():
        ix = np.unique([j for l in b['lines'].values() for j in l['ids']])
        for key in b['order']:
            db,_ = cache.field(key)
            if np.isfinite(db).all():
                dense.append(key)
            need[key] = int(np.isnan(db[ix]).sum())
        print('line',k,len(ix),sum(need[key] for key in b['order']),flush=True)
    cache.close()
    prev = previous('screen')['rows']
    by = {k:{b['anchor']:prev[k][b['anchor']]} for k,b in p['floors'].items()}
    pins = {}
    with ProcessPoolExecutor(8) as workers:
        for key,rows,pin in workers.map(replay, [(root,key) for key in dense]):
            k,s = key.rsplit('.',1)
            if s in prev[k]:
                assert rows == prev[k][s]
            by[k][s] = rows
            pins[key] = pin
    choices = {}
    for k, table in by.items():
        assert set(prev[k]) <= set(table)
        choices[k] = shared.choose(table,p['floors'][k]['anchor'])
        print('cached 5cm',k,len(table),choices[k][-1],flush=True)
    print('cache', shared.save(root/'cached.json',dict(pool=digest(root/'screen/pool.json'),
          rows=by, fields=pins, choices=choices, need=need)),flush=True)


if __name__ == '__main__':
    assert __debug__ and h.commit()==shared.VERSION
    root = Path(sys.argv[1]).resolve()
    assert root.parent == shared.ROOT and root.name.startswith('wifinav_ap_floor48_')
    {'plan':plan,'cached':cached}[sys.argv[2]](root)
