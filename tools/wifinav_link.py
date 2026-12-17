"""Paired, unrestricted-width Train references. Freeze relocation before scoring tasks."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import sys
import time

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from wifinav_link_radio import (SRC, SOURCE, SPEC, NAV, PICKS, inputs, read, jobs, collect,
                                load, checked, digest, write, commit, ranges)
from wifinav_potential import simple, traversable
from wifinav_trade import (price, choose, evaluate, classify, Engine, build, TIE,
                           trace, nav, obstacles, EPS, search)
from wifinav_trade_tasks import attach
from wifinav_trade_sites import stats, select
from wifinav_trade_review import summary, release
from wifinav_recovery import score
from wifinav_spatial import pieces
from wifinav_site_report import floor_map, pack

RADIO = 'afee495026c3a486564aa27dece58faafde8201cc412548513e749f572f99835'
CLEAN = '1d204baae3983f5107d80e2cda953e1e047dd0b418b30ec3c85d3f2dda2819f6'
PREV = SRC.parent/'wifinav_potential_20261217/run02'


def matrix(e, w, n):
    m = csr_matrix((w, tuple(e.T)), shape=(n, n))
    m = m + m.T
    assert m.nnz == 2*len(e) and np.min(m.data) > 0
    return m


def cuts(engine, p, edges, tree, db):
    for i in range(0, len(edges), 8192):
        yield from engine.batch(p, edges[i:i+8192], tree, db)


def weights(engine, p, edges, tree, db):
    return np.fromiter((price(v) for _, _, v in cuts(engine, p, edges, tree, db)),
                       dtype=float, count=len(edges))


class Lazy:
    """Only expand edge runs when the unconstrained minimum violates the cap."""
    def __init__(self, engine, p, tree, db, mat):
        self.engine, self.p, self.tree, self.db, self.mat = engine, p, tree, db, mat
        self.cache, self.cost = {}, {}

    def __getitem__(self, a):
        if a not in self.cache:
            sl = slice(*self.mat.indptr[a:a+2])
            adjacent = [(a, int(b)) for b, w in zip(self.mat.indices[sl], self.mat.data[sl])
                        if np.isfinite(w)]
            links = []
            for i, j, parts in cuts(self.engine, self.p, adjacent, self.tree, self.db):
                v = j if i == a else i
                runs = tuple((t < -75, d) for t, d in parts if d > 0)
                links.append((v, sum(d for _, d in parts), runs if i == a else runs[::-1], .05))
                self.cost[a, v] = price(parts)
            self.cache[a] = links
        return self.cache[a]


def solve(p, mat, s, t, valid, limit):
    # Every removed edge has failed the same Habitat test in at least one direction.
    # The lower bound is recomputed on the remaining graph after every removal.
    while True:
        lo, pred = dijkstra(mat, indices=t, return_predecessors=True)
        if not np.isfinite(lo[s]):
            return None
        path, value = trace(pred, t, s)[::-1], float(lo[s])
        if limit is not None:
            tree, db, cap, engine = limit
            pts, ids, ds = pieces(p[path], tree)
            from wifinav_recovery import peak
            if peak(pts, db[ids] < -75, ds) > cap+EPS:
                lazy = Lazy(engine, p, tree, db, mat)
                answer = search(lazy, s, t, cap, p, prices=lazy.cost, lower=lo)
                if answer is None:
                    return None
                path, value = answer
        bad = [(a,b) for a,b in zip(path,path[1:]) if not valid(a,b)]
        if not bad:
            back = dijkstra(mat, indices=s)
            if abs(value-lo[s]) > TIE:
                reverse = search(lazy, t, s, cap, p, prices=lazy.cost, lower=back)
                assert reverse and abs(value-reverse[1]) < TIE
            else:
                assert abs(value-back[t]) < TIE
            return path, value
        for a,b in bad:
            mat[a,b] = mat[b,a] = np.inf


def grid_at(key):
    _, z = read(SRC, key)
    meta = load(checked(PREV/'summary.json', CLEAN))
    with np.load(checked(PREV/(key+'.npz'), meta['clean'][key]['sha'])) as src:
        z['ij'] = src['edges']
    assert len(z['ij']) == meta['clean'][key]['kept']
    return z


def probes(info, p):
    good = np.flatnonzero(np.isfinite(p).all(axis=1))
    tree = cKDTree(p[good,::2])
    with np.load(checked(SOURCE/'geo'/(info['key']+'.npz'),info['archive'])) as a:
        pts, offsets = a['pts'], a['offset']
    for n, group in enumerate(info['probes'], 1):
        j = group[0]['line']
        d, ix = tree.query(pts[offsets[j:j+2]+j])
        assert d.max() < 1.e-6
        yield n, tuple(map(int, good[ix]))


def evidence(p, path, tree, db, u):
    val = evaluate(p, path, tree, db, u)
    _, ids, d = pieces(p[path], tree)
    val['covered'] = float(d[db[ids] >= -67].sum())
    return val


def row(p, e, s, t, net, valid, centers, tree, db, u, engine):
    w = np.linalg.norm(p[e[:,0]]-p[e[:,1]], axis=1)
    near = solve(p, matrix(e,w,len(p)), s,t,valid,None)
    if near is None:
        return dict(kind='unknown', reason='disconnected', base=None, alt=None,
                    obvious=False, material=False)
    base = evidence(p,near[0],tree,db,u)
    assert abs(base['length']-near[1]) < TIE

    def constrained(cap, worst):
        v, graph = net(worst)
        result = solve(p, graph, s,t,valid,(tree,v,cap,engine))
        if result is None:
            return None
        route, cost = result
        alt = evidence(p,route,tree,db,u)
        if alt['uncertain']:
            alt['cost'] = cost
        else:
            assert abs(cost-alt['cost']) < TIE and alt['high'] <= cap+EPS
        return alt

    reason = ''
    try:
        state, alt = choose(base, constrained)
    except RuntimeError as exc:
        if 'budget exhausted' not in str(exc):
            raise
        state, alt, reason = 'unknown', None, 'budget'
    if state == 'change' and not simple(p[alt['line'],::2]):
        state, alt, reason = 'unknown', None, 'loop'
    if state == 'unknown' and not reason:
        reason = 'radio'
    tag = (classify(p,centers,base,alt) if state == 'change' else
           dict(kind=state,material=False,obvious=False))
    for v in (base,alt):
        if v is not None and 'line' in v:
            v['points'] = p[v.pop('line')][:,::2].tolist()
    return dict(base=base, alt=alt, reason=reason, **tag)


def process(args):
    from wifinav_v2_routes import legal
    from objectnav_floor_protocol import SingleFloor
    from audit_objectnav_benchmark import physical_check
    out, stage, j, shard, parts = args
    source = out.parent/'radio01'
    cfg = load(checked(source/'plan.json', RADIO))
    spec = load(out/'protocol.json')
    assert cfg['spec'] == SPEC and digest(Path(__file__)) == spec['code']
    item = cfg['jobs'][j]
    job = item['job']
    key = job['key']
    folder = out/stage
    path = folder/f'{j}-{shard}.json'
    if path.exists():
        data = load(path)
        assert data['pin'] == digest(out/'protocol.json') and data['job'] == job
        return digest(path)
    info,g,fid,_ = inputs(key)
    finder,y,tol = nav(info,g,fid)
    z = grid_at(key)
    p,e = z['p'],z['ij']
    tree = cKDTree(z['xyz'][:,::2])
    db,u,hashes = collect(source,j,z)
    field = floor_map(tree.data)
    origin = np.array(field['origin'])
    ij = np.rint((tree.data-origin)/.02).astype(int)[:,::-1]
    seq = np.ravel_multi_index(tuple(ij.T), field['shape'])
    order = np.argsort(seq)
    mask = np.zeros(field['shape'],bool)
    mask[tuple(ij.T)] = True
    centers = obstacles(mask,origin)
    if stage == 'map' and shard == 0:
        # Quantize only for display. Store exact threshold masks separately.
        assert np.max(np.abs(db)) < 327
        field.update(site=job['site'], height=g['config']['ap_height_above_floor_m'],
            rx=g['config']['rx_height_above_floor_m'], n=len(db), unresolved=int(u.sum()),
            db=pack(np.rint(db[order]*100).astype('<i2')), invalid=pack(np.packbits(u[order])),
            weak=pack(np.packbits(db[order] < -75)), covered=pack(np.packbits(db[order] >= -67)))
        write(folder/f'field{j}.json',dict(field=field, receipts=hashes))
    engine = Engine(out/'segments.so',False)

    @lru_cache(None)
    def shared(worst):
        v = np.where(u,-85. if worst else -75.,db)
        return v, weights(engine,p,e,tree,v)

    @lru_cache(None)
    def edge(a,b):
        return legal(finder,p[a],p[b],y,tol)

    def one(pt, edges, s, t):
        def valid(a,b):
            if max(a,b) < len(p):
                return edge(min(a,b),max(a,b))
            return legal(finder,pt[a],pt[b],y,tol)

        def net(worst):
            v,w = shared(worst)
            extra = edges[len(e):]
            if len(extra):
                w = np.r_[w,weights(engine,pt,extra,tree,v)]
            return v, matrix(edges,w,len(pt))

        return row(pt,edges,s,t,net,valid,centers,tree,db,u,engine)

    rows = {}
    if stage == 'map':
        for n,(s,t) in list(probes(info,p))[shard::parts]:
            rows[n] = one(p,e,s,t)
            if len(rows)%10 == 0:
                print(stage,j,shard,len(rows),flush=True)
    else:
        freeze = load(out/'freeze.json')
        assert freeze['protocol'] == digest(out/'protocol.json') and key in freeze['floors']
        rule = SingleFloor(finder,y,tol,.2,500)
        tasks = {t['source_row']:t for t in g['tasks'] if t['floor']==fid}
        for no,record in list(enumerate(info['rows'],1))[shard::parts]:
            t = tasks[record['row']]
            native = np.asarray(t['native'])
            physical_check(finder,native.tolist(),y,tol)
            assert rule.is_stop(native[-1],np.array(t['verified_viewpoints_xyz']))
            pt, edges, geo = attach(p,e,native)
            edges = np.vstack((e,traversable(finder,pt,edges[len(e):])))
            r = one(pt,edges,geo[0],geo[-1])
            if r['base'] is not None:
                assert np.array_equal(np.asarray(r['base']['points'])[[0,-1]],native[[0,-1],::2])
                if all(legal(finder,a,b,y,tol) for a,b in zip(native,native[1:])):
                    assert r['base']['length'] <= np.linalg.norm(np.diff(native,axis=0),axis=1).sum()+TIE
            r.update(number=no,cat=t['category'],native=native[:,::2].tolist())
            rows[t['source_row']] = r
            print(stage,j,shard,no,r['kind'],r['reason'],flush=True)
    write(path,dict(pin=digest(out/'protocol.json'),job=job,blocks=hashes,rows=rows))
    return digest(path)


def merge(out, stage, j, parts):
    rows = {}
    files = {}
    field = out/'map'/f'field{j}.json'
    hashes = load(field)['receipts']
    for i in range(parts):
        path = out/stage/f'{j}-{i}.json'
        data = load(path)
        assert data['blocks'] == hashes and data['pin'] == digest(out/'protocol.json')
        assert not (set(rows) & set(data['rows']))
        rows.update(data['rows'])
        files[path.name] = digest(path)
    return rows, files


def freeze(out, cfg, parts):
    floors, files = {}, {}
    for j,item in enumerate(cfg['jobs']):
        key = item['job']['key']
        rows, checks = merge(out,'map',j,parts)
        assert set(rows) == {str(i+1) for i in range(len(inputs(key)[0]['probes']))}
        files.update(checks)
        a = floors.setdefault(key,dict(arms={}))
        a['arms'][item['arm']] = dict(j=j,stats=stats(list(rows.values())),
            field=digest(out/'map'/f'field{j}.json'),site=item['job']['site'])
    for key,f in floors.items():
        arms = f['arms']
        f['selected'] = 'AB'[select({i:arms[k]['stats'] for i,k in enumerate(sorted(arms))})]
    doc = dict(floors=floors,files=files,protocol=digest(out/'protocol.json'))
    path = out/'freeze.json'
    if path.exists():
        assert doc == load(path)
    else:
        write(path,doc)
    print('freeze',digest(path),flush=True)


def export(out, parts):
    doc = load(out/'freeze.json')
    panel, baseline, chosen, trial, files = {}, {}, {}, {}, {}
    prev = load(checked(PREV/'summary.json',CLEAN))
    potential = sum(bool(r['shield']) for name,h in prev['files'].items()
                    for r in load(checked(PREV/name,h))['rows'])
    assert potential == 73
    totals = dict(n=0,uncertain=0)
    for key,f in doc['floors'].items():
        panel[key] = [str(t['row']) for t in inputs(key)[0]['rows']]
        for k,r in f['arms'].items():
            j = r['j']
            data = load(checked(out/'map'/f'field{j}.json',r['field']))['field']
            totals['n'] += data['n']
            totals['uncertain'] += data['unresolved']
            rows,hashes = merge(out,'tasks',j,parts)
            files.update(hashes)
            assert set(rows)==set(panel[key])
            r['stats_tasks'] = summary(list(rows.values()))
            r.update(rows=rows,grid=data)
        a = f['arms']['A']
        chosen[key] = f['arms'][f['selected']]
        baseline[key], trial[key] = a, f['arms'].get('B',a)
        for i in panel[key]:
            assert a['rows'][i]['native'] == trial[key]['rows'][i]['native']
            x,y = [arm['rows'][i]['base'] for arm in (a,trial[key])]
            if x and y:
                assert x['points'] == y['points']
    assert sum(map(len,panel.values())) == 488
    diag = {}
    for name,layout in [('original',baseline),('selected',chosen),('trial',trial)]:
        rows = [r for f in layout.values() for r in f['rows'].values()]
        diag[name] = dict(summary(rows), reasons=Counter(r['reason'] for r in rows if r['reason']),
            pass_near=sum(bool(r['base']) and r['base']['verdict']=='pass' for r in rows),
            rescued=sum(bool(r['alt']) and r['base']['verdict']=='fail' for r in rows))
    gate = release(panel,baseline,chosen,PICKS,potential,0)
    doc.update(freeze=digest(out/'freeze.json'),tasks=files,counts=diag,gate=gate,totals=totals)
    write(out/'review.json',doc)
    print(diag,gate,totals,digest(out/'review.json'),flush=True)


def main(out, parts=2):
    cfg = load(checked(out.parent/'radio01/plan.json',RADIO))
    assert cfg['jobs'] == sorted(jobs(),key=lambda q:(q['n'],q['arm']))
    protocol = dict(radio=RADIO,clean=CLEAN,nav=NAV,commit=commit(),code=digest(Path(__file__)),
                    spec=SPEC,shards=parts)
    if not out.exists():
        out.mkdir()
        build(out/'segments.so',False)
        write(out/'protocol.json',protocol)
    assert load(out/'protocol.json') == protocol
    for stage in ('map','tasks'):
        (out/stage).mkdir(exist_ok=True)
        with ProcessPoolExecutor(12) as pool:
            pending = []
            for j,item in enumerate(cfg['jobs']):
                while not item['reuse'] and not all(
                    (out.parent/'radio01'/f'{j}_{a}'/'done.json').is_file()
                    for a,b in ranges(item['n'])):
                    for work in pending:
                        if work.done():
                            work.result()
                    time.sleep(12)
                pending.extend(pool.submit(process,(out,stage,j,i,parts)) for i in range(parts))
            for work in pending:
                print(work.result(),flush=True)
        if stage == 'map':
            freeze(out,cfg,parts)
    export(out,parts)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
