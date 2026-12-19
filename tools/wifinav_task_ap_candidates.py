"""Nominate task-specific AP sites on frozen geometry; final RSSI is computed separately."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import multiprocessing as mp
from pathlib import Path

import numpy as np
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from wifinav_ap5 import contrast, probes
from wifinav_task_ap_assignment import location, reserve_random
from wifinav_detour import enclosed, obstacles, trace
from wifinav_grid2 import checked, commit, digest, load, write
from wifinav_link import floor_map, matrix, simple
from wifinav_position import BASE, ROOT, sources
from wifinav_position_bound import SITES
from wifinav_swap_compare import ORIGINAL, PRE, old
from wifinav_trade import offset

SEED = 'wifinav-task-ap-v1'
MIN_SEPARATION_M = 1.30
RULE = {
    'cut_radii_m': [.85, 1.10], 'cut_fractions': [.5, 1/3, 2/3],
    'max_endpoint_snap_m': .06, 'max_detour_m': 12.,
    'ray_samples_m': .12, 'min_site_distance_m': MIN_SEPARATION_M,
    'min_original_distance_on_small_floors_m': .25,
    'min_distinct_span_m': 1., 'min_distinct_offset_m': .50,
    'rank_weights': {'branch': 1., 'lateral': .35, 'same_channel': .85,
                     'extra_distance_penalty': .35},
}
LOCAL_RULE = dict(min_offset_m=.20, sample_margin_m=.01, min_length_m=.60,
                  cut_radii_m=(.22, .35, .50), cut_fractions=(.2, .35, .5, .65, .8), max_extra_m=3.)


def point_samples(line, step=RULE['ray_samples_m']):
    """Sample horizontal segment midpoints at a bounded spacing."""
    d = np.r_[0., np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
    n = max(1, int(np.ceil(d[-1]/step)))
    t = d[-1]*(np.arange(n)+.5)/n
    return np.column_stack([np.interp(t,d,axis) for axis in line.T]), d[-1]/n


def compact(line):
    """Remove duplicate and straight-through points without changing geometry."""
    keep = np.r_[True, np.linalg.norm(np.diff(line,axis=0),axis=1)>1e-8]
    line = line[keep]
    if len(line)<3:
        return line
    a,b = np.diff(line,axis=0)[:-1], np.diff(line,axis=0)[1:]
    turn = (np.abs(a[:,0]*b[:,1]-a[:,1]*b[:,0])>1e-10) | ((a*b).sum(axis=1)<=0.)
    return line[np.r_[True,turn,True]]


def geometry_options(line, p, mat, good, index, centers, *, local=False, accept=None):
    """Temporary bounded detour probes, never edges or routes for final scoring."""
    delta, ends = index.query(line[[0,-1]])
    if (delta>RULE['max_endpoint_snap_m']).any() or ends[0]==ends[1]:
        return [], 'endpoint_probe_unavailable'
    s,t = map(int,good[ends])
    d = np.r_[0., np.cumsum(np.linalg.norm(np.diff(line,axis=0),axis=1))]
    if d[-1]<(LOCAL_RULE['min_length_m'] if local else 1.5):
        return [], 'short_geometry'
    out,seen=[],set()
    cut = mat.copy()
    settings = LOCAL_RULE if local else RULE
    max_extra = settings['max_extra_m'] if local else RULE['max_detour_m']
    for f in settings['cut_fractions']:
        center = np.array([np.interp(f*d[-1],d,v) for v in line.T])
        for radius in settings['cut_radii_m']:
            nodes = good[index.query_ball_point(center,radius)]
            if not len(nodes) or s in nodes or t in nodes:
                continue
            for j in nodes:
                cut.data[cut.indptr[j]:cut.indptr[j+1]] = np.inf
            distance,pred = dijkstra(cut,indices=s,return_predecessors=True,
                                     limit=float(d[-1]+max_extra))
            for j in nodes:
                sl = slice(cut.indptr[j],cut.indptr[j+1])
                cut.data[sl] = mat.data[sl]
            if not np.isfinite(distance[t]):
                continue
            path = trace(pred,s,t)
            key = tuple(path)
            if key in seen:
                continue
            seen.add(key)
            q = compact(np.vstack((line[0],p[path,::2],line[-1])))
            run,gap = offset(line,q)
            qualifies = (gap>=LOCAL_RULE['min_offset_m']+LOCAL_RULE['sample_margin_m'] if local
                         else run>=RULE['min_distinct_span_m'])
            if not qualifies or not simple(q):
                continue
            if accept and not accept(q):
                continue
            length = float(np.linalg.norm(np.diff(q,axis=0),axis=1).sum())
            out.append(dict(length=length,span=run,max_gap=gap,
                            islands=[] if local else enclosed(line,q,centers),points=q.tolist()))
    if local:
        # Keep inexpensive deviations at different points of the route. Differences
        # much larger than the new threshold need not rank ahead of a local bypass.
        out.sort(key=lambda v:(v['length'],-v['max_gap']))
        unique = {}
        for v in out:
            unique.setdefault(tuple(map(tuple, v['points'])), v)
        out = list(unique.values())
    else:
        out.sort(key=lambda v:(not v['islands'],v['length'],-v['span']))
    return out[:6 if local else 4], 'geometry_witness' if out else 'no_detour_found_by_probe'


def branch_score(near, alt, near_step, alt_step):
    """Rank APs with more direct obstruction on the near route than on a detour."""
    decisions = np.zeros(near.shape[1])
    detour_extra = max(0.,len(alt)*alt_step-len(near)*near_step)
    for h in (1,2,3):
        x = (near>=h).sum(axis=0)*near_step
        y = (alt>=h).sum(axis=0)*alt_step
        usable = 1.-(alt>=h).mean(axis=0)
        decisions += np.clip(x-y-RULE['rank_weights']['extra_distance_penalty']*detour_extra,0.,3.)*usable
    return decisions/3.


def pick_sites(floor, row, ids, xyz, rank, lateral, branches, *, seed=SEED, proposals=2, reserved=None):
    """Pick one uniform control and ranked proposals with spatial diversity."""
    if len({location(x) for x in xyz}) <= proposals:
        raise ValueError(f'{floor}/{row}: insufficient legal candidate sites')
    # Tie ranks reproducibly without consistently favoring near-center pool IDs.
    ordered = sorted(range(len(ids)), key=lambda j: sha256(json.dumps(
        [seed,floor,str(row),int(ids[j])+1],separators=(',',':')).encode()).digest())
    random = ordered[0] if reserved is None else reserved
    remaining = [j for j in ordered if location(xyz[j]) != location(xyz[random])]
    chosen=[]
    for _ in range(proposals):
        j = max(remaining,key=lambda k:(float(rank[k]),float(lateral[k])))
        chosen.append((j,'route_contrast' if branches[j]>0 else
                       'lateral_contrast' if lateral[j]>0 else 'seeded_fallback'))
        viable = [k for k in remaining if k!=j and np.linalg.norm(xyz[k,::2]-xyz[j,::2])
                  >=MIN_SEPARATION_M]
        if len(viable)>=proposals-len(chosen):
            remaining = viable
        else:
            # Narrow floor; exclusion from the original remains mandatory.
            remaining = [k for k in remaining if location(xyz[k]) != location(xyz[j])]
    return chosen+[(random,'seeded_random')]


def nominate_floor(job):
    import drjit as dr
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    dr.set_thread_count(2)
    from run_objectnav_ap_radio import physical_mesh
    from wifinav_branch_sites import traces
    from wifinav_val_complete import BASE as val

    k,rows,info,ref,seed,proposals,local = job
    s,fid = k.split('.')
    prior = old(k)
    if not set(rows)<=set(prior['rows']):
        raise ValueError(f'out-of-population source row on {k}')
    g = load(checked(ROOT/info['geometry'],info['sha']))
    world = physical_mesh(checked(ROOT/'data/scene_datasets'/g['source_ref'],ref['asset']))[0]
    pool = load(checked(val/(s+'.pool.json'),ref['pool']))['floors'][fid]['candidates']
    orig = ref['points'][0]
    if orig['failed'] or orig['xyz']!=info['ap'] or orig['xyz']!=pool[orig['rank']-1]['xyz']:
        raise ValueError(f'{k}: original layout or install check disagrees')
    xyz = np.array([a['xyz'] for a in pool])
    passed = np.ones(len(pool),bool)
    for a in ref['rejected']:
        j = a['rank']-1
        if a['xyz']!=pool[j]['xyz'] or not a['failed'] or not passed[j]:
            raise ValueError(f'{k}: install audit does not match the pool')
        passed[j] = False
    if int(passed.sum())!=ref['passing'] or len(pool)!=ref['total'] or not passed[orig['rank']-1]:
        raise ValueError(f'{k}: inconsistent install audit')

    distance = np.linalg.norm((xyz-orig['xyz'])[:,::2],axis=1)
    min_distance = MIN_SEPARATION_M
    ids = np.flatnonzero(passed & (distance>=min_distance))
    if len({location(xyz[j]) for j in ids}) < max(len(rows), proposals + 1):
        min_distance = RULE['min_original_distance_on_small_floors_m']
        ids = np.flatnonzero(passed & (distance>=min_distance))
    if len({location(xyz[j]) for j in ids}) < max(len(rows), proposals + 1):
        raise ValueError(f'{k}: insufficient legal sites for a distinct task layout')
    ids = np.asarray(sorted({location(xyz[j]): j for j in reversed(ids)}.values()), dtype=int)
    sites = xyz[ids]
    reserved = reserve_random(k, rows, ids, sites, seed)
    ground = np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
    tree = cKDTree(ground[:,::2])
    if local is None:
        with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
            p,e = z['p'],z['edges']
        good = np.flatnonzero(np.isfinite(p).all(axis=1))
        index = cKDTree(p[good,::2])
        mat = matrix(e,np.linalg.norm(p[e[:,0]]-p[e[:,1]],axis=1),len(p))
        fm = floor_map(ground[:,::2]); origin = np.array(fm['origin'])
        ij = np.rint((ground[:,::2]-origin)/.02).astype(int)[:,::-1]
        mask = np.zeros(fm['shape'],bool)
        mask[tuple(ij.T)] = True
        centers = obstacles(mask,origin)

    result = {}
    for i in rows:
        line = np.asarray(prior['rows'][i]['base']['points'],float)
        if local is None:
            alternatives,geometry = geometry_options(line,p,mat,good,index,centers)
        else:
            item = local[i]
            alternatives,geometry = item['alternatives'],item['geometry']
        xz0,valid,lateral_step = probes(line,tree)
        xz,steps = zip(*(point_samples(np.asarray(r['points'])) for r in alternatives)) if alternatives else ((),())
        xy = np.concatenate((xz0.reshape(-1,2),*xz),axis=0)
        rx = np.column_stack((xy[:,0],np.full(len(xy),info['y']),xy[:,1]))
        hits = traces(world,sites,rx)
        base_probe = hits[:xz0.size//2].reshape(-1,5,len(sites))
        lateral = contrast(base_probe,valid,lateral_step)
        best = np.zeros(len(sites))
        start = xz0.size//2
        for coords,step,alt in zip(xz,steps,alternatives):
            score = branch_score(base_probe[:,0],hits[start:start+len(coords)],
                                 lateral_step,step)
            # An obstacle witness in the approximate graph is a stronger signal.
            score *= 1. if alt['islands'] else RULE['rank_weights']['same_channel']
            best = np.maximum(best,score)
            start += len(coords)
        if start!=len(hits):
            raise ValueError(f'{k}/{i}: ray result length changed')
        ranked = best+RULE['rank_weights']['lateral']*lateral
        chosen = pick_sites(k,i,ids,sites,ranked,lateral,best,seed=seed,proposals=proposals,reserved=reserved[i])
        result[i] = dict(geometry=geometry,alternatives=alternatives,
            sites=[dict(orig,mode='original',proxy=0.)]+[
                dict(rank=int(ids[j])+1,xyz=pool[ids[j]]['xyz'],failed=[],mode=mode,
                     proxy=float(ranked[j]),branch=float(best[j]),lateral=float(lateral[j]),
                     distance=float(distance[ids[j]])) for j,mode in chosen])
        print(k,i,geometry,[a['rank'] for a in result[i]['sites']],flush=True)
    return k,dict(graph=prior['graph'],pool=ref['pool'],asset=ref['asset'],
                  mountable=int(passed.sum()),candidate_count=len(ids),
                  minimum_original_distance_m=min_distance,rows=result)


def map_probes(k, rows, info):
    from wifinav_task_ap_sparse import exact_reference, probe_lines
    from wifinav_position import scene

    prior = old(k)
    g,finder,mesh = scene(info)
    if mesh!=prior['mesh']:
        raise ValueError(f'{k}: navigation mesh changed')
    fid = k.split('.')[1]
    y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    native = {str(t['source_row']):np.asarray(t['native']) for t in g['tasks'] if t['floor']==fid}
    with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
        p,e = z['p'],z['edges']
    good = np.flatnonzero(np.isfinite(p).all(axis=1))
    index = cKDTree(p[good,::2])
    mat = matrix(e,np.linalg.norm(p[e[:,0]]-p[e[:,1]],axis=1),len(p))
    result = {}
    for i in rows:
        base = exact_reference(finder,y,tol,p,e,native[i],prior['rows'][i]['base'])
        def accept(q):
            return bool(probe_lines(finder,y,tol,base,[{'points':q}]))
        alts,state = geometry_options(base[:,::2],p,mat,good,index,None,local=True,accept=accept)
        result[i] = dict(geometry=state,alternatives=alts)
        print(k,i,state,len(alts),flush=True)
    return k,dict(graph=prior['graph'],mesh=mesh,rows=result)


def freeze_probes(output, protocol, workers):
    p = load(protocol)
    grid,_ = sources()
    if output.exists():
        raise FileExistsError(output)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(map_probes,k,rows,grid[k]) for k,rows in p['floors'].items()]
        results = dict(f.result() for f in futures)
    write(output,dict(commit=commit(),driver=digest(Path(__file__)),protocol=digest(protocol),
                      local_probe=LOCAL_RULE,floors=results))
    print('probe evidence',digest(output),flush=True)


def nominate(out, floors, *, seed=SEED, workers=4, proposals=2, protocol=None, local=None):
    """Build one frozen candidate table from only the requested episode inventory."""
    if workers<1 or proposals<1 or not floors or not seed:
        raise ValueError('expected floors, seed and positive worker/proposal counts')
    grid,_ = sources()
    sites = load(checked(PRE/'sites01/sites.json',SITES))['floors']
    jobs=[]
    if local is not None:
        local_hash = digest(local)
        proof = load(local)
        if (proof['protocol'],proof['commit'],proof['driver']) != (protocol,commit(),digest(Path(__file__))):
            raise ValueError('map probes come from a different protocol or code version')
        if set(proof['floors'])!=set(floors):
            raise ValueError('map probes use a different floor set')
    for k, values in sorted(floors.items()):
        rows = sorted((str(i) for i in values),key=int)
        if k not in sites or not rows or len(set(rows))!=len(rows):
            raise ValueError(f'invalid or duplicate floor rows on {k}')
        evidence = proof['floors'][k] if local is not None else None
        if evidence is not None and (set(evidence['rows'])!=set(rows) or evidence['graph']!=old(k)['graph']):
            raise ValueError(f'{k}: probe task set or navigation graph changed')
        jobs.append((k,rows,grid[k],sites[k],seed,proposals,evidence['rows'] if evidence else None))
    out.mkdir(parents=True)
    if workers==1:
        results = dict(map(nominate_floor,jobs))
    else:
        with ProcessPoolExecutor(max_workers=workers,mp_context=mp.get_context('spawn')) as pool:
            results = dict(pool.map(nominate_floor,jobs))
    report = out/'nominations.json'
    write(report,dict(commit=commit(),code=digest(Path(__file__)),protocol=protocol,rule=RULE,
                     seed=seed,original=ORIGINAL,sites=SITES,proposals=proposals,floors=results,
                     assignment='strict_unique_mm', **({'local_probe':LOCAL_RULE,'probe_sha256':local_hash} if local is not None else {})))
    print('nominations',digest(report),sum(len(r['rows']) for r in results.values()),flush=True)
    return report


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['nominate','local-geometry'])
    parser.add_argument('output',type=Path)
    parser.add_argument('protocol',type=Path)
    parser.add_argument('--seed',default=SEED)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--proposals',type=int,default=2)
    parser.add_argument('--local-probe',type=Path,help='map evidence from the local-geometry command')
    args = parser.parse_args()
    if args.action=='local-geometry':
        freeze_probes(args.output,args.protocol,args.workers)
    else:
        nominate(args.output,load(args.protocol)['floors'],seed=args.seed,workers=args.workers,
                 proposals=args.proposals,protocol=digest(args.protocol),local=args.local_probe)
