"""Audit a sparse AP candidate screen using the same frozen dense radio results."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from wifinav_grid2 import checked, digest, load, write
from wifinav_link import attach, matrix, simple, solve, traversable
from wifinav_position import BASE, scene, sources
from wifinav_recovery import score
from wifinav_spatial import pieces
from wifinav_swap_compare import PRE, old
from wifinav_trade import TIE, offset, price
from wifinav_v2_routes import legal


def exact_reference(finder, y, tol, nodes, edges, native, frozen):
    """Repeat the frozen graph's geometric solve to recover the original heights."""
    p, e, end = attach(nodes, edges, native)
    e = np.vstack((edges, traversable(finder, p, e[len(edges):])))
    w = np.linalg.norm(p[e[:,0]]-p[e[:,1]],axis=1)
    answer = solve(p, matrix(e,w,len(p)), end[0], end[-1],
                   lambda a,b: legal(finder,p[a],p[b],y,tol), None)
    if answer is None:
        raise ValueError('the original geometric route no longer exists')
    line, length = answer
    base = p[line]
    if base[:,::2].tolist() != frozen['points'] or abs(length-frozen['length']) >= TIE:
        raise ValueError('geometric reference changed')
    return base


def probe_lines(finder, y, tol, base, alternatives, *, max_gap=False):
    """Probes lack stored heights; reconstruct and verify them, or exclude them."""
    near = base[:,::2]
    other = []
    for a in alternatives:
        xz = np.asarray(a['points'], float)
        if not np.array_equal(xz[[0,-1]], near[[0,-1]]) or not simple(xz):
            continue
        p = np.array([finder.snap_point(np.array([x, y, z], np.float32)) for x, z in xz])
        if (not np.isfinite(p).all() or np.any(abs(p[:,1]-y) > tol+1e-5)
                or np.max(np.linalg.norm(p[:,::2]-xz, axis=1)) > .025):
            continue
        p = p.astype(float)
        p[:,::2] = xz
        p[[0,-1]] = base[[0,-1]]
        if not all(legal(finder, a, b, y, tol) for a,b in zip(p,p[1:])):
            continue
        span, gap = offset(near, xz)
        other.append((p, gap if max_gap else span))
    return other


def evidence(parts, db, mask):
    _, ids, lengths = parts
    v = score(parts, db, mask)
    bad = db[ids] < -75
    uncertain = mask[ids]
    return dict(v, weak_lower=float(lengths[bad & ~uncertain].sum()),
                weak_upper=float(lengths[bad | uncertain].sum()),
                uncertain_cells=int(len(np.unique(ids[uncertain]))),
                cost_low=price(zip(np.where(uncertain,-75.,db[ids]),lengths)),
                cost_high=price(zip(np.where(uncertain,-85.,db[ids]),lengths)))


def cannot_gain(near):
    # A competing route cannot reduce either weak exposure measure by 0.5 m
    # if even the worst possible near-route total is smaller. Nor can it rescue
    # a continuous segment over 2 m in that case. This says nothing about coverage.
    return near['weak_upper'] < .5-1e-7


def probe_status(near, alt, span):
    """Explain whether a probe provides enough evidence to shortlist the site."""
    if span < 1 or alt['verdict'] != 'pass' or alt['length'] <= near['length']+TIE:
        return 'geometry_or_service'
    if alt['high'] > min(2.,near['low'])+1e-9:
        return 'longest_weak_segment'
    if near['verdict'] != 'fail' and alt['cost_high'] >= near['cost_low']-TIE:
        return 'route_cost'
    if ((near['low']>2.05 and alt['high']<=1.95)
            or near['weak_lower']-alt['weak_upper']>=.5 or near['low']-alt['high']>=.5):
        return 'shortlist'
    return 'weak_exposure_gain'


def audit_floor(job):
    k, frozen, info, path, pin, jobs, mapping, original_signal = job
    orig = old(k)
    g, finder, mesh = scene(info)
    if mesh != orig['mesh'] or frozen['graph'] != orig['graph']:
        raise ValueError(f'{k}: navigation input changed')
    fid = k.split('.')[1]
    y, tol = g['floors'][fid]['y'], g['config']['floor_tolerance_m']
    rx2 = np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
    with np.load(checked(PRE/'base01'/(k+'.npz'),orig['graph'])) as z:
        nodes, edges = z['p'], z['edges']
    native = {str(t['source_row']):np.asarray(t['native']) for t in g['tasks'] if t['floor']==fid}
    fields = {}
    if original_signal is not None:
        rank, = {v['sites'][0]['rank'] for v in frozen['rows'].values()}
        key = f"{k}.{rank}"
        if original_signal != orig['field']:
            raise ValueError(f'{k}: original radio hash mismatch')
        with np.load(checked(BASE/'fields'/(k+'.npz'),original_signal)) as z:
            if not np.array_equal(rx2,z['xyz']):
                raise ValueError(f'{k}: original radio coordinates changed')
            fields[key] = (z['xyz'],z['clean'],z['uncertain'],orig['rows'])
    elif path is not None:
        for j in jobs:
            key = j['key']
            rec = load(checked(path/'solved'/(key+'.json'), mapping[key]))
            if rec['plan'] != pin or rec['job'] != j:
                raise ValueError(f'{key}: field from a different batch')
            with np.load(checked(Path(rec['source']),rec['signal'])) as z:
                fields[key] = (z['xyz'], z['clean'], z['uncertain'], rec['rows'])
    if fields:
        rx = next(iter(fields.values()))[0]
        if any(not np.array_equal(rx,f[0]) for f in fields.values()):
            raise ValueError(f'{k}: map sampling differs across APs')
        tree = cKDTree(rx[:,::2])
    tree2 = cKDTree(rx2[:,::2])
    rows, per_site = {}, defaultdict(set)
    paired = Counter()
    for i, item in frozen['rows'].items():
        base = exact_reference(finder,y,tol,nodes,edges,native[i],orig['rows'][i]['base'])
        alt = probe_lines(finder,y,tol,base,item['alternatives'])
        paths = [(base,0.), *alt]
        base_cells, *probe_cells = [pieces(line,tree2)[1] for line,_ in paths]
        needed = np.unique(np.concatenate([base_cells,*probe_cells]))
        sites = [f"{k}.{s['rank']}" for s in item['sites']]
        for key in sites:
            per_site[key].update(map(int,needed))
        cases = {}
        if fields:
            parts = [pieces(line,tree) for line,_ in paths]
            for key in (sites[:1] if original_signal else sites):
                _,db,u,table = fields[key]
                a,*bs = [evidence(ps,db,u) for ps in parts]
                statuses = [probe_status(a,b,span) for (_,span),b in zip(alt,bs)]
                predicted = 'shortlist' in statuses
                dense = table[i]['base']
                if any(abs(dense[key]-a[key]) > 1e-7 for key in ('length','low','high','exposed')):
                    raise ValueError(f'{key}/{i}: shadow replay and dense base score differ')
                gold = table[i]['kind'] in ('separated','channel') and table[i]['material']
                paired.update(paired_candidates=1,dense_material=int(gold),shadow_material=int(predicted),
                              shadow_missed=int(gold and not predicted),dense_unresolved=int(table[i]['kind']=='unknown'),
                              shadow_only=int(predicted and not gold),
                              near_only_no_gain=int(cannot_gain(a)),
                              near_only_material_missed=int(gold and cannot_gain(a)))
                if gold and not predicted:
                    paired.update('miss_'+s for s in (set(statuses) or {'no_legal_probe'}))
                cases[key] = dict(shadow=predicted,dense=gold,dense_kind=table[i]['kind'],
                                  near=a,probes=[dict(b,screen=s) for b,s in zip(bs,statuses)])
        rows[i]=dict(receiver_ids=needed.tolist(),near_receiver_ids=np.unique(base_cells).tolist(),
                     geometry_proposed=len(item['alternatives']),
                     geometry_legal=len(alt),paired_replay=cases)
    return k,dict(grid=info['grid'],mesh=mesh,graph=orig['graph'],rows=rows,
                  site_receivers={k:sorted(v) for k,v in sorted(per_site.items())},
                  dense_receivers=len(rx2)*len(per_site),sparse_receivers=sum(map(len,per_site.values())),
                  shadow_counts=dict(paired) if fields else None)


def audit(nom, output, shadow, workers, original_2cm=False):
    n=load(nom)
    grid,originals=sources()
    jobs=defaultdict(list)
    mapping={}
    pin=None
    if shadow is not None:
        p=load(shadow/'plan.json'); m=load(shadow/'manifest.json'); pin=digest(shadow/'plan.json')
        if p['nominations'] != digest(nom) or p['stage']!='screen' or m['plan']!=pin or p['step']!=.05:
            raise ValueError('shadow replay requires this nomination manifest and its complete dense 5 cm screen')
        for j in p['jobs']:
            jobs[j['floor']].append(j)
        mapping=m['files']
        if set(mapping)!={j['key'] for j in p['jobs']}:
            raise ValueError('incomplete dense screen')
    payload=[(k,f,grid[k],shadow,pin,jobs[k],mapping,originals[k]['sha'] if original_2cm else None)
             for k,f in n['floors'].items()]
    output.mkdir()
    summary=Counter()
    files={}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for k,r in pool.map(audit_floor,payload):
            p=output/(k+'.json'); write(p,r); files[k]=digest(p)
            summary.update({c:r[c] for c in ('dense_receivers','sparse_receivers')})
            if r['shadow_counts'] is not None:
                summary.update(r['shadow_counts'])
            summary.update(floors=1,tasks=len(r['rows']),viable_probes=sum(v['geometry_legal']>0 for v in r['rows'].values()))
            print(k,len(r['rows']),r['sparse_receivers'],r['dense_receivers'],flush=True)
    write(output/'manifest.json',dict(nominations=digest(nom),runtime_code=digest(Path(__file__)),
        shadow_plan=pin,shadow_manifest=digest(shadow/'manifest.json') if shadow else None,
        original_2cm={k:originals[k]['sha'] for k in files} if original_2cm else None,
        counts=dict(summary),scope='candidate screen only; not a radio or route reference',files=files))
    print(dict(summary),digest(output/'manifest.json'),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('nominations',type=Path)
    p.add_argument('output',type=Path)
    replay = p.add_mutually_exclusive_group()
    replay.add_argument('--shadow',type=Path)
    replay.add_argument('--original-2cm',action='store_true')
    p.add_argument('--workers',type=int,default=4)
    a=p.parse_args()
    audit(a.nominations,a.output,a.shadow,a.workers,a.original_2cm)
