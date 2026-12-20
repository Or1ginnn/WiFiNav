"""Frozen 20-task cross-scene comparison. Never select sites using final-resolution labels."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
from time import monotonic

import numpy as np
from scipy.spatial import cKDTree

import wifinav_ap_pool as pool
from wifinav_ap_extend import DRIVER, PILOT_VERSION, strong
from wifinav_grid2 import checked, commit, digest, load, write
from wifinav_position import BASE, scene, sources, evaluator, tasks
from wifinav_spatial import pieces
from wifinav_swap_compare import PRE, ORIGINAL, SEGMENTS, check_pair, old
import wifinav_task_ap as trial
from wifinav_task_ap_assignment import location
from wifinav_task_ap_candidates import SITES
from wifinav_task_ap_retry import FULL, FULL_PICK, metrics
from wifinav_task_ap_sparse import exact_reference

SEED = 'wifinav-ap-cross-scene-01'
EXCLUDED = """5cdEh9F2hJL 6s7QHgap2fW 7MXmsvcQjpJ CrMo8WxCyVb DYehNKdT76V GLAQ4DNUx5U LT9Jq6dN3Ea MHPLjHsuG27 QaLdnwvtxbs TEEsavR23oF VBzV5z6i1WS XB4GS9ShBRE a8BtkwhxdRV bCPU9suPUw9 bxsVRursffK cvZr5TUy5C5 eF36g7L6Z9M k1cupFYWXJ6 mL8ThkuaVTM p53SfW6mjZe q3zU7Yy5E5s q5QZSEeHe5g qyAac8rV8Zk wcojb4TFT35 y9hTuugGdiq yr17PDCnDDW ziup5kvtCCR zt1RVoi7PcG""".split()
ARMS = ('random', 'line', 'hybrid')
CODE = Path(__file__)
RULE = dict(seed=SEED, per_floor=2, cap=48, side_top=4, screen_per_arm=2, final_per_arm=1,
            grid_m=[.05, .02], gap_m=.2, saving_m=.5, side_m=[.15, .60], near_db=pool.rank.NEAR_DB,
            prefer_tie='line', min_count=10, min_net=2, release=False)


def token(*parts):
    return sha256(json.dumps([SEED, *parts], separators=(',', ':')).encode()).digest()


def draw(k, lengths):
    # One deterministic draw per half, including ties, without reading RF outcomes.
    ids = sorted(lengths, key=lambda i: (lengths[i], int(i)))
    mid = len(ids)//2
    return [min(group, key=lambda i: token('episode', k, i)) for group in (ids[:mid], ids[mid:])]


def positions(k, i, ref, f):
    opts = [dict(site=s, arm=trial.arm_of(s)) for s in f['rows'][i]['sites']]
    t = dict(floor=k, row=i, id=k+':'+i, options=opts)
    legal = {}
    ordered = pool.sites(t, ref, f, set(), legal=legal)
    first, = (location(o['site']['xyz']) for o in opts if o['arm'] == 'random')
    second = min(legal.keys()-{first}, key=lambda x: token('independent-random', k, i, x))
    if any(location(s['xyz']) == second for s in ordered):
        ordered = pool.sites(t, ref, f, {second})
    assert len(ordered) == RULE['cap']
    sites = [legal[first], legal[second], *ordered]
    assert len({location(s['xyz']) for s in sites}) == len(sites)
    assert all(not s['failed'] and s['distance'] >= 1.3 for s in sites)
    return opts[0]['site'], sites


def plan(root):
    assert sha256(json.dumps(EXCLUDED).encode()).hexdigest() == '1736a806e71594611910e0761ec77a121289534fbfa1be6cb97a8f8d275c4305'
    grid = sources()[0]
    floors = sorted(k for k in grid if k.split('.')[0] not in EXCLUDED)
    assert len(floors) == 10 and len({k.split('.')[0] for k in floors}) == 8
    assert sum(len(grid[k]['rows']) for k in floors) == 223
    audit = load(checked(PRE/'sites01/sites.json', SITES))['floors']
    nominations = load(checked(FULL/'nominate/nominations.json', FULL_PICK))
    assert nominations['sites'] == SITES
    jobs, batch = {}, {}
    out = root/'screen'
    out.mkdir(exist_ok=True)
    assert not (out/'pool.json').exists() and not (out/'blocks.sqlite').exists()
    for k in floors:
        info = grid[k]
        f = nominations['floors'][k]
        prior = old(k)
        g, finder, mesh = scene(info)
        fid = k.split('.')[1]
        assert mesh == prior['mesh'] and prior['graph'] == f['graph']
        y, tol = g['floors'][fid]['y'], g['config']['floor_tolerance_m']
        origin = finder.get_bounds()[0]
        r, c = np.nonzero(finder.get_topdown_view(.05, info['y'], tol))
        xyz = np.column_stack((float(origin[0])+.05*c, np.full(len(r), info['y']), float(origin[2])+.05*r))
        path = out/(k+'.npy')
        np.save(path, xyz)
        rx = digest(path)
        tree = cKDTree(xyz[:, ::2])
        native = {str(t['source_row']): np.asarray(t['native']) for t in g['tasks'] if t['floor'] == fid}
        with np.load(checked(PRE/'base01'/(k+'.npz'), prior['graph'])) as z:
            nodes, edges = z['p'], z['edges']
        lengths = {i: v['base']['length'] for i, v in prior['rows'].items()}
        assert set(lengths) == set(f['rows'])
        for group, i in zip(('short', 'long'), draw(k, lengths)):
            base = exact_reference(finder, y, tol, nodes, edges, native[i], prior['rows'][i]['base'])
            orig, sites = positions(k, i, audit[k], f)
            assert orig['xyz'] == info['ap']
            names = []
            for s in sites:
                key = k+'.'+str(s['rank'])
                j = jobs.setdefault(key, dict(key=key, floor=k, site=s, prior=orig, n=len(xyz),
                                             geometry=info['sha'], mesh=mesh, rx=rx, rows=[]))
                assert j['site'] == s and i not in j['rows']
                j['rows'].append(i)
                names.append(key)
            batch[k+':'+i] = dict(floor=k, row=i, group=group, length=lengths[i], random=names[:2],
                order=names[2:], xy=base[:, ::2].tolist(), line=[a.tolist() for a in pieces(base, tree)],
                n2=info['n'], rx2=info['grid'])
            print('draw', k, group, i, round(lengths[i], 2), len(xyz), info['n'], flush=True)
    assert len(batch) == 20
    write(out/'pool.json', dict(rule=RULE, excluded=EXCLUDED, base=commit(), driver=digest(CODE),
          signals=digest(pool.CODE), source=ORIGINAL, spec=trial.radio.SPEC, calibration=pool.rank.REPLAY_CAL,
          proposals=FULL_PICK, model_revision=None, jobs=jobs, tasks=batch, cache={}))
    print('frozen', digest(out/'pool.json'), 'jobs', len(jobs))


def read_plan(root):
    p = load(root/'screen/pool.json')
    assert p['base'] == commit() and p['rule'] == RULE and p['spec'] == trial.radio.SPEC
    assert p['driver'] == digest(CODE) and p['signals'] == digest(pool.CODE)
    return p


def rank_floor(cache, batch):
    requests = defaultdict(list)
    for t in batch.values():
        for j in t['order']:
            requests[j].extend(t['line'][1])
    cache.fill(requests, 'line')
    scores, strips, side = {}, {}, defaultdict(list)
    for n, t in batch.items():
        j = cache.p['jobs'][t['order'][0]]
        xyz = np.load(checked(cache.rxdir/(t['floor']+'.npy'), j['rx']))
        ids, ds = strips[n] = pool.strip(t['xy'], xyz)
        _, ix, d = map(np.asarray, t['line'])
        scores[n] = rows = {}
        for k in t['order']:
            db, u = cache.field(k)
            assert np.isfinite(db[ix]).all()
            weak = db[ix] < -75
            uncertain = u[ix] | (np.abs(db[ix]+75) <= RULE['near_db'])
            rows[k] = dict(lower=float(d @ (weak & ~uncertain)), upper=float(d @ (weak | uncertain)))
        for k in pool.select(rows)['top']:
            side[k].extend(ids[ids >= 0].tolist())
    cache.fill(side, 'side')
    picks = {}
    for n, rows in scores.items():
        ids, ds = strips[n]
        for k in pool.select(rows)['top']:
            db, u = cache.field(k)
            assert np.isfinite(db[ids[ids >= 0]]).all()
            cost = 1. + (db < -75) + np.clip((-75.-db)/10., 0., 1.)
            ok = (ids >= 0) & ~u[ids] & (np.abs(db[ids]+75.) > RULE['near_db'])
            rows[k]['contrast'] = pool.proxy(np.where(ok, cost[ids], np.inf), ds)
        picks[n] = dict(pool.select(rows), random=batch[n]['random'])
    return dict(pool=cache.pin, scores=scores, picks=picks)


def choose(rows):
    # Two tasks per floor. Compare every collision-free pair before opening any 2 cm field.
    ns = sorted(rows)
    assert len(ns) == 2 and all(len(rows[n]) == 2 for n in ns)

    def value(pair):
        m = [metrics(o) for o in pair]
        return (sum(trial.known(o) for o in pair), sum(map(strong, m)), sum(v['confirmed'] for v in m),
                sum(v.get('material', False) for v in m), sum(v['saved_m'] or 0. for v in m),
                -sum(o['alt']['length']-o['base']['length'] for o in pair if o['alt']),
                tuple(-o['site']['rank'] for o in pair))

    valid = (pair for pair in product(*(rows[n] for n in ns))
             if len({location(o['site']['xyz']) for o in pair}) == len(ns))
    return dict(zip(ns, max(valid, key=value)))


def nominations(root, p, floor):
    r = load(root/'screen'/(floor+'.rank.json'))
    assert r['pool'] == digest(root/'screen/pool.json')
    selected = defaultdict(set)
    for n, t in p['tasks'].items():
        if t['floor'] != floor:
            continue
        assert list(r['scores'][n]) == t['order']
        picks = dict(pool.select(r['scores'][n]), random=t['random'])
        assert picks == r['picks'][n]
        for arm in ARMS:
            assert len(set(picks[arm])) == 2
            for key in picks[arm]:
                selected[key].add(n)
    return {k: sorted(v) for k, v in sorted(selected.items())}

def solve_field(cache, key, ids):
    job = cache.p['jobs'][key]
    k = job['floor']
    db, u = cache.field(key)
    assert len(db) == job['n'] and np.isfinite(db).all()
    info = cache.grid[k]
    prior = old(k)
    g, f, mesh = scene(info)
    _, fid, rx = trial.inputs(cache.rxdir, job, cache.grid)
    assert mesh == job['mesh'] == prior['mesh']
    ground = np.load(checked(BASE/'grids'/(k+'.npy'), info['grid']))
    with np.load(checked(PRE/'base01'/(k+'.npz'), prior['graph'])) as z:
        nodes, edges = z['p'], z['edges']
    y, tol = g['floors'][fid]['y'], g['config']['floor_tolerance_m']
    solver = evaluator(f, y, tol, nodes, edges, rx, db, u, checked(PRE/'base01/segments.so', SEGMENTS),
                       floor_xyz=ground)
    numbers = {n.split(':')[1]: n for n in ids}
    src = [t for t in g['tasks'] if t['floor'] == fid and str(t['source_row']) in numbers]
    rows = {str(i): r for i, r in tasks(f, y, tol, nodes, edges, src, solver)}
    assert len(numbers) == len(ids) == len(rows)
    for i, r in rows.items():
        r['number'] = prior['rows'][i]['number']
    check_pair({i: prior['rows'][i] for i in numbers}, rows)
    options = {numbers[i]: dict(r, site=job['site']) for i, r in rows.items()}
    return dict(pool=cache.pin, field=sha256(db.tobytes()+u.tobytes()).hexdigest(), options=options)


def save_once(path, data):
    if path.exists():
        if load(path) != data:
            raise ValueError('frozen data changed: '+str(path))
    else:
        write(path, data)


def render(root, stage, unit):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    assert os.environ['CUDA_VISIBLE_DEVICES'] and ',' not in os.environ['CUDA_VISIBLE_DEVICES']
    initialize()
    p = read_plan(root)
    start = monotonic()
    if stage == 'screen':
        cache = pool.Signals(root/stage, p, rxdir=root/stage)
        cache.grid = sources()[0]
        group = {n: t for n, t in p['tasks'].items() if t['floor'] == unit}
        assert len(group) == 2
        rank = cache.dest/(unit+'.rank.json')
        if not rank.exists():
            save_once(rank, rank_floor(cache, group))
        jobs = nominations(root, p, unit)
    else:
        final = locked(root)
        cache = pool.Signals(root/stage, final, rxdir=BASE/'grids')
        cache.grid = sources()[0]
        jobs = {unit: final['pairs'][unit]}
    for key in jobs:
        cache.fill({key: np.arange(cache.p['jobs'][key]['n'])}, stage)
        assert np.isfinite(cache.field(key)[0]).all()
    cache.conn.close()
    save_once(cache.dest/(unit+'.ready.json'), dict(pool=cache.pin, jobs=jobs))
    print('ready', stage, unit, round(monotonic()-start, 1), flush=True)


def solve(root, stage, unit):
    p = read_plan(root)
    if stage == 'screen':
        cache = pool.Signals(root/stage, p, rxdir=root/stage)
        jobs = nominations(root, p, unit)
    else:
        final = locked(root)
        cache = pool.Signals(root/stage, final, rxdir=BASE/'grids')
        jobs = {unit: final['pairs'][unit]}
    cache.grid = sources()[0]
    assert load(cache.dest/(unit+'.ready.json')) == dict(pool=cache.pin, jobs=jobs)
    fields = {k: solve_field(cache, k, ids) for k, ids in jobs.items()}
    cache.conn.close()
    dest = cache.dest/(unit+'.solved.json')
    save_once(dest, fields)
    print('solved', stage, unit, digest(dest), flush=True)


def freeze(root):
    p = read_plan(root)
    screen = root/'screen'
    out = root/'final'
    out.mkdir(exist_ok=True)
    pairings, selected, receipts, jobs = defaultdict(set), {}, {}, {}
    for k in sorted({t['floor'] for t in p['tasks'].values()}):
        ranked = load(screen/(k+'.rank.json'))['picks']
        path = screen/(k+'.solved.json')
        fields = load(path)
        receipts[k] = dict(choices=digest(screen/(k+'.rank.json')), fields=digest(path))
        assert set(fields) == set(nominations(root, p, k))
        for key, ns in nominations(root, p, k).items():
            field = fields[key]
            assert field['pool'] == digest(screen/'pool.json') and sorted(field['options']) == ns
            assert all(o['site'] == p['jobs'][key]['site'] for o in field['options'].values())
        for arm in ARMS:
            matched = choose({n: [fields[key]['options'][n] for key in v[arm]] for n, v in ranked.items()})
            for n, o in matched.items():
                key = k+'.'+str(o['site']['rank'])
                assert key in ranked[n][arm]
                t = p['tasks'][n]
                pairings[key].add(n)
                jobs[key] = dict(p['jobs'][key], n=t['n2'], rx=t['rx2'])
                selected.setdefault(n, {})[arm] = dict(key=key, screen=metrics(o), known=trial.known(o))
    assert len(selected) == 20 and all(set(v) == set(ARMS) for v in selected.values())
    spec = dict(screen=digest(screen/'pool.json'), receipts=receipts, driver=digest(CODE),
                pairs={key: sorted(v) for key, v in pairings.items()}, selected=selected,
                jobs=jobs, cache={}, rule=RULE, model_revision=None)
    save_once(out/'pool.json', spec)
    print('locked', digest(out/'pool.json'), len(jobs), 'fields', sum(j['n'] for j in jobs.values()), 'points')
    for arm in ARMS:
        print('screen', arm, sum(strong(v[arm]['screen']) for v in selected.values()))


def locked(root):
    path = root/'final/pool.json'
    m = load(checked(path, (root/'final/selection.sha256').read_text().strip()))
    assert m['screen'] == digest(root/'screen/pool.json') and m['driver'] == digest(CODE)
    return m


def label(o):
    m = metrics(o)
    return dict(ap=o['site']['rank'], xyz=o['site']['xyz'], known=trial.known(o), kind=o['kind'],
                base=o['base']['verdict'], strict=strong(m), metrics=m,
                extra_m=o['alt']['length']-o['base']['length'] if o['alt'] else None)


def summarize(rows):
    old_hits = {n for n, v in rows.items() if v['original']['strict']}
    table = {}
    for arm in ('original', *ARMS):
        hits = {n for n, v in rows.items() if v[arm]['strict']}
        lost = [n for n, v in rows.items() if v['original']['known'] and not v[arm]['known']]
        table[arm] = dict(strict=len(hits), gain=sorted(hits-old_hits), loss=sorted(old_hits-hits),
                          net=len(hits)-len(old_hits), lost_known=lost,
                          confirmed=sum(v[arm]['metrics']['confirmed'] for v in rows.values()),
                          kinds=dict(Counter(v[arm]['kind'] for v in rows.values())))
    return table


def report(root):
    p = read_plan(root)
    m = locked(root)
    freeze(root)  # reproduce selection from the 5 cm receipts, refusing any changes
    output, data, receipts = {}, {}, {}
    for key, ns in m['pairs'].items():
        path = root/'final'/(key+'.solved.json')
        field = load(path)[key]
        assert field['pool'] == digest(root/'final/pool.json') and sorted(field['options']) == ns
        for n, o in field['options'].items():
            assert o['site'] == m['jobs'][key]['site'] and o['base']['points'] == p['tasks'][n]['xy']
        data[key] = field['options']
        receipts[key] = digest(path)
    for n, t in p['tasks'].items():
        prior = old(t['floor'])['rows'][t['row']]
        assert prior['base']['points'] == t['xy']
        output[n] = dict(original=label(dict(prior, site=p['jobs'][t['order'][0]]['prior'])))
        for arm in ARMS:
            output[n][arm] = label(data[m['selected'][n][arm]['key']][n])
    table = summarize(output)
    scenes = sorted({n.split('.')[0] for n in output})
    groups = {s: summarize({n: v for n, v in output.items() if n.split('.')[0] == s}) for s in scenes}
    for arm in ARMS:
        assert len({(n.split(':')[0], location(v[arm]['xyz'])) for n, v in output.items()}) == len(output)
        q = table[arm]
        q['screen'] = sum(strong(v[arm]['screen']) for v in m['selected'].values())
        q['above_random'] = q['strict'] > table['random']['strict']
        q['eligible'] = (q['strict'] >= RULE['min_count'] and q['net'] >= RULE['min_net']
                         and q['above_random'] and not q['lost_known'])
    preferred = max(('line', 'hybrid'), key=lambda arm: (table[arm]['eligible'], table[arm]['strict']))
    save_once(root/'result.json', dict(selection=digest(root/'final/pool.json'), files=receipts,
        table=table, scenes=groups, rows=output, release=False,
        next_candidate=preferred if table[preferred]['eligible'] else None))
    print(json.dumps(table), digest(root/'result.json'))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('root', type=Path)
    cli.add_argument('action', choices=('plan', 'render', 'solve', 'freeze', 'report', 'queue'))
    cli.add_argument('stage', choices=('screen', 'final'), nargs='?')
    cli.add_argument('unit', nargs='?')
    a = cli.parse_args()
    root = a.root.resolve()
    if not __debug__ or root.parent != pool.PARENT or not root.name.startswith('wifinav_task_ap_20261220_holdout'):
        raise ValueError('isolated diagnostics root required')
    assert commit() == PILOT_VERSION and digest(trial.CODE) == DRIVER
    if a.action == 'queue':
        p = read_plan(root)
        if a.stage == 'screen':
            sizes = {t['floor']: t['n2'] for t in p['tasks'].values()}
        else:
            sizes = {key: j['n'] for key, j in locked(root)['jobs'].items()}
        print(*sorted(sizes, key=lambda k: (-sizes[k], k)))
    elif a.action in ('render', 'solve'):
        assert a.stage and a.unit
        (render if a.action == 'render' else solve)(root, a.stage, a.unit)
    else:
        dict(plan=plan, freeze=freeze, report=report)[a.action](root)


if __name__ == '__main__':
    main()
