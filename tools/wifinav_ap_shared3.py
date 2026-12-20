"""Replay per-floor AP sharing on existing, paired 5 cm and 2 cm radio fields.

All geometry is the original 2 cm graph. Only screen records enter the allocation.
The AP pool comes from old development experiments, not an independent test.
"""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

ROOT = Path('runtime/diagnostics').resolve()
DEV = ROOT / 'wifinav_task_ap_20261220_expand02'
MANIFESTS = '25765ed71f589665e5f5d1be8904e6a6c7c12844bdefef4984ccd4d945fe614b'
DENSE = 'c36a283667aa80ef38e560379521c75bfbba9adc1c3c57f7b3189c86aefba27c'
SPARSE = 'b17e3c062a7c59dd331e308c5703e07bc43454def1c88093bf3ff1f991de9bd3'
VERSION = '96bdaabc616b735e20d8140484020d1796d3c559'


def merit(row):
    return int(row['known']), int(row['strict']), int(row['confirmed'])


def choose(screen, original):
    """Nested floor budgets. Keep earlier allocations on ties, including the original."""
    if original not in screen or not screen[original]:
        raise ValueError('missing baseline')
    slots = sorted(screen[original])
    if not all(set(rows) == set(slots) for rows in screen.values()):
        raise ValueError('unpaired floor')
    def assign(sites):
        picks = {r: max(sites, key=lambda k: merit(screen[k][r])) for r in slots}
        return picks, tuple(map(sum, zip(*(merit(screen[k][r]) for r, k in picks.items()))))

    sites = [original]
    result = []
    for budget in range(1, 4):
        picks, score = assign(sites)
        if budget > 1:
            # The best marginal improvement wins; numeric site rank breaks ties.
            best = None
            for k in sorted(set(screen)-set(sites), key=int):
                use, gain = assign(sites+[k])
                if gain > score:
                    best, picks, score = k, use, gain
            if best is not None:
                sites.append(best)
        result.append(dict(sites=list(sites), picks=picks, score=list(score)))
    return result


def index_hash(paths):
    from wifinav_grid2 import digest
    return sha256(''.join(str(f.relative_to(ROOT))+':'+digest(f)+'\n' for f in paths).encode()).hexdigest()


def inventory():
    from wifinav_ap_holdout import pool, trial, commit, load, checked, digest
    assert commit() == VERSION and pool.PARENT == ROOT
    assert index_hash(sorted((DEV/'dense').glob('*.json'))) == DENSE
    dense = load(DEV/'dense/plan.json')
    sparse = load(checked(DEV/'sparse/pool.json', SPARSE))
    assert dense['pool'] == SPARSE and sparse['spec'] == trial.radio.SPEC
    paths = [ROOT/'wifinav_task_ap_20261219_fine_hits01/final/manifest.json',
             *sorted(DEV.glob('*/final/manifest.json'))]
    assert len(paths) == 25 and index_hash(paths) == MANIFESTS
    pairs = defaultdict(dict)
    first = {}
    for path in paths:
        m = load(path)
        p = load(checked(path.parent/'plan.json', m['plan']))
        assert (p['step'], p['stage'], p['spec']) == (.02, 'final', trial.radio.SPEC)
        for j in p['jobs']:
            k, a, key = j['floor'], j['site'], j['key']
            s = str(a['rank'])
            assert key == k+'.'+s and not a['failed']
            assert first.setdefault(k, str(j['prior']['rank'])) == str(j['prior']['rank'])
            rec = path.parent/'solved'/(key+'.json')
            if s in pairs[k]:
                assert s == first[k] and pairs[k][s]['xyz'] == a['xyz']
                continue
            pairs[k][s] = dict(key=key, xyz=a['xyz'], mesh=j['mesh'], geometry=j['geometry'],
                               fine=[str(rec), m['files'][key]], rx=j['rx'], plan=m['plan'])
    assert len(pairs) == 16 and sum(map(len,pairs.values())) == 47
    for folder,pin in pool.RUNS:
        m = load(checked(folder/'manifest.json', pin))
        p = load(checked(folder/'plan.json', m['plan']))
        assert (p['step'], p['stage'], p['spec']) == (.05, 'screen', trial.radio.SPEC)
        for j in p['jobs']:
            k,s = j['floor'], str(j['site']['rank'])
            if k not in pairs or s not in pairs[k]:
                continue
            a = pairs[k][s]
            assert j['site']['xyz'] == a['xyz'] and j['mesh'] == a['mesh'] and j['geometry'] == a['geometry']
            rec = folder/'solved'/(a['key']+'.json')
            a.setdefault('screen', [str(rec),m['files'][a['key']]])
            a.setdefault('rx5',j['rx'])
    for k,by_site in pairs.items():
        assert len({tuple(x['xyz']) for x in by_site.values()}) == len(by_site)
        for s,a in by_site.items():
            if 'screen' in a:
                continue
            key = a['key']
            assert key in dense['jobs']
            j = sparse['jobs'][key]
            assert j['site']['xyz'] == a['xyz'] and j['mesh'] == a['mesh'] and j['geometry'] == a['geometry']
            a['rx5'] = j['rx']
            a['screen'] = [None,load(DEV/'dense'/(key+'.json'))['field']]
    seed = {x['id'] for x in pool.view20().values()}
    return {k: dict(original=first[k], sites=by_site, pilot=sorted(x.split(':')[1] for x in seed
                    if x.split(':')[0] == k)) for k,by_site in sorted(pairs.items())}


def field(a, mode, grid, prior, ground):
    import numpy as np
    from wifinav_ap_holdout import pool, load, checked, sources
    src,pin = a[mode]
    k = a['key'].rsplit('.', 1)[0]
    if src is None:
        assert mode == 'screen'
        c = pool.Signals.__new__(pool.Signals)
        c.p = load(checked(DEV/'sparse/pool.json', SPARSE))
        c.pin, c.fields, c.grid, c.rxdir = SPARSE, {}, grid, pool.PILOT/'screen'
        c.conn = sqlite3.connect('file:'+str(DEV/'sparse/blocks.sqlite')+'?mode=ro',uri=True)
        try:
            db,u = c.field(a['key'])
        finally:
            c.conn.close()
        assert sha256(db.tobytes()+u.tobytes()).hexdigest() == pin
        xyz = np.load(checked(c.rxdir/(k+'.npy'),a['rx5']))
        ref = {}
    else:
        rec = load(checked(Path(src),pin))
        assert rec['job']['site']['xyz'] == a['xyz'] and rec['job']['key'] == a['key']
        if mode == 'fine':
            assert rec['plan'] == a['plan'] and rec['graph'] == prior['graph']
        if rec['reused']:
            assert mode == 'fine' and rec['signal'] == prior['field'] == sources()[1][k]['sha']
            return None, prior['rows'], rec['signal']
        with np.load(checked(Path(rec['source']),rec['signal'])) as z:
            xyz,db,u = z['xyz'], z['clean'], z['uncertain']
        ref,pin = rec['rows'],rec['signal']
    expected = ground if mode == 'fine' else np.load(checked(pool.PILOT/'screen'/(k+'.npy'),a['rx5']))
    assert np.array_equal(xyz,expected) and len(xyz)==len(db)==len(u) and np.isfinite(db).all()
    return (xyz,db,u),ref,pin


def compact(row):
    from wifinav_ap_holdout import label
    r = label(row)
    m = r.pop('metrics')
    r.pop('xyz')
    r.update(confirmed=m['confirmed'], gap=m['gap_m'], saved=m['saved_m'],
             base_weak=row['base']['exposed'], base_length=row['base']['length'])
    return r


def run_one(args):
    import numpy as np
    from wifinav_ap_holdout import (sources, scene, old, BASE, PRE, checked, SEGMENTS,
                                   evaluator, tasks, check_pair)
    k,s,a,mode = args
    grid = sources()[0]
    prior = old(k)
    assert grid[k]['grid'] == a['rx']
    ground = np.load(checked(BASE/'grids'/(k+'.npy'),a['rx']))
    signal,ref,pin = field(a,mode,grid,prior,ground)
    if signal is None:
        rows = ref
    else:
        g,f,mesh = scene(grid[k])
        assert mesh == prior['mesh'] == a['mesh']
        with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
            p,e = z['p'],z['edges']
        fid = k.split('.')[1]
        y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
        solver = evaluator(f,y,tol,p,e,*signal,checked(PRE/'base01/segments.so',SEGMENTS),floor_xyz=ground)
        src = [t for t in g['tasks'] if t['floor'] == fid]
        rows = {str(i):r for i,r in tasks(f,y,tol,p,e,src,solver)}
    check_pair(prior['rows'],rows)
    for i,r in ref.items():
        assert rows[i]['base'] == r['base'] and rows[i]['alt'] == r['alt'] and rows[i]['kind']==r['kind'], (k,s,i)
    out = {i: compact(dict(row,site=dict(rank=int(s),xyz=a['xyz']))) for i,row in rows.items()}
    return k,s,out,pin,len(ref)

def save(path, obj):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()+b'\n'
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError('would replace a different record')
    else:
        with path.open('xb') as f:
            f.write(raw)
    return sha256(raw).hexdigest()


def run(out, workers):
    from wifinav_grid2 import digest, checked, load
    if not __debug__ or not 1 <= workers <= 16:
        raise ValueError('enable checks and use 1 to 16 CPU workers')
    info = inventory()
    signature = save(out/'inventory.json',info)
    cfg = dict(commit=VERSION, driver=digest(Path(__file__)), inventory=signature, model_revision=None)
    lock = None
    for mode in ['screen','fine']:
        if mode == 'fine':
            assert load(checked(out/'allocation.json',lock))['config'] == cfg
        jobs = [(k,s,a,mode) for k,v in info.items() for s,a in v['sites'].items()]
        jobs.sort(key=lambda x: -len(info[x[0]]['sites']))
        rows = {k:{} for k in info}
        refs, fields = 0, {}
        with ProcessPoolExecutor(workers) as workers_pool:
            for k,s,r,pin,n in workers_pool.map(run_one,jobs):
                assert s not in rows[k] and set(info[k]['pilot']) <= set(r)
                rows[k][s] = r
                refs += n
                fields[k+'.'+s] = pin
                print(mode,k,s,len(r),n,flush=True)
        for k,by in rows.items():
            assert set(info[k]['sites']) == set(by)
            assert len({tuple(sorted(slot)) for slot in by.values()}) == 1
        bundle = dict(config=cfg, rows=rows, fields=fields, matched=refs, allocation=lock)
        pin = save(out/(mode+'.json'), bundle)
        print('closed',mode,pin,flush=True)
        if mode == 'screen':
            budget = {k:choose(by,info[k]['original']) for k,by in rows.items()}
            lock = save(out/'allocation.json',dict(config=cfg,screen=pin,choices=budget))
            print('frozen',lock,flush=True)
    print('verified',pin,flush=True)


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser()
    cli.add_argument('output',type=Path)
    cli.add_argument('--workers',type=int,default=8)
    args = cli.parse_args()
    dest = args.output.resolve()
    if dest.parent != ROOT or not dest.name.startswith('wifinav_ap_shared3_'):
        raise ValueError('isolated diagnostic directory required')
    run(dest,args.workers)
