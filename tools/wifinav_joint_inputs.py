"""Extract two fixed paths per valid task, before observing ray-tracing outputs."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np

from wifinav_wide_routes import checked_floor, code, digest


def choose(rows):
    targets = [
        ((21,),1,10), ((15,),0,6), ((15,),1,13),
        ((9,),0,8), ((9,),1,11),
        ((21,21),1,12), ((15,21),0,9), ((9,21),1,10),
        ((9,15),0,7), ((9,9),1,11)]
    selected=[]
    seen=set()
    for powers,rescue,length in targets:
        pool=[r for r in rows if r['wide_both_frozen3']=='1' and
              r['task'].split('.')[0] not in seen and int(r['assigned_rescue'])==rescue
              and tuple(sorted(int(p.split('@')[1]) for p in r['assigned'].split('+')))==powers]
        row=min(pool,key=lambda r:(abs(float(r['short_length'])+float(r['optimal_length'])-length),r['task']))
        selected.append(row)
        seen.add(row['task'].split('.')[0])
    return selected


def sample(path, route):
    dist = np.r_[0., np.linalg.norm(np.diff(path, axis=0), axis=1).cumsum()]
    if (np.diff(dist) <= 0).any():
        raise ValueError("degenerate path")
    n = math.ceil(dist[-1] / .02)
    ends = np.linspace(0., dist[-1], n+1)
    centers = (ends[:-1]+ends[1:])*.5

    def xyz(s):
        return np.stack([np.interp(s, dist, col) for col in path.T], axis=1)+[0., .6, 0.]

    bounds = xyz(ends)
    return dict(rx=xyz(centers), s=centers, step=np.diff(ends), route=np.full(n, route),
                edge_start=bounds[:-1], edge_end=bounds[1:])


def estimate(rows):
    n = links = paths = unique_paths = unique_links = 0
    for row in rows:
        for leg in ['short', 'optimal']:
            if not row[leg+'_length']:
                if row['state'] != 'over' or leg != 'optimal':
                    raise ValueError('missing length')
                continue
            count = math.ceil(float(row[leg+'_length'])/.02)
            cost = count * len(row['assigned'].split('+'))
            n += count
            links += cost
            paths += 1
            if leg=='short' or row['state']!='same':
                unique_paths += 1
                unique_links += cost
    return dict(tasks=len(rows), routes=paths, samples=n, links=links,
                routes_without_same=unique_paths, links_without_same=unique_links)


def export(q,c,w,out,row):
    key, tid = row['task'].split(':')
    header, inp, tree, data, gains, valid, _ = checked_floor(
        argparse.Namespace(floor=key, quality=q, graph=c, out=w))
    saved = w/'solved'/(key+'.json')
    check = json.loads((w/'checks'/(key+'.json')).read_bytes())
    solved = json.loads(saved.read_bytes())
    if digest(saved)!=check['solved_sha'] or any(solved[k]!=v for k,v in header.items()):
        raise ValueError('unverified solve')
    sites, powers = zip(*(pair.split('@') for pair in row['assigned'].split('+')))
    tx = np.array([inp['sites'][i] for i in sites])+[0.,1.6,0.]
    powers = list(map(int,powers))
    ids = [header['sites'].index(i) for i in sites]
    layout = [int(x) for pair in zip(ids,powers) for x in pair]
    if len(ids)==1:
        layout += [-1,0]
    task = solved['tasks'][tid]
    rec = task['layouts'][code(layout)]
    u, _, base = data[2][tid]
    if (not rec['strict'] or rec['path']<0 or rec['state']!='change' or
            base.tolist()!=task['base_ids']):
        raise ValueError('invalid planned route')
    points = np.vstack([data[0],u])
    alt = task['paths'][rec['path']]
    if (alt[0], alt[-1])!=(base[0],base[-1]):
        raise ValueError('inconsistent endpoints')
    legs = [sample(points[base],0), sample(points[alt],1)]
    for name,leg in zip(['short','optimal'],legs):
        if abs(leg['step'].sum()-float(row[name+'_length'])) > 1.e-6:
            raise ValueError('route length mismatch')
    tensors = {k:np.concatenate([leg[k] for leg in legs]) for k in legs[0]}
    delta, grid = tree.query(tensors['rx'][:,::2])
    if not valid[grid].all():
        raise ValueError('invalid mask')
    trend = gains[np.ix_(ids,grid)].T + powers
    dest = out/(key+'.npz')
    with dest.open('xb') as handle:
        np.savez_compressed(handle, **tensors, task=row['task'], tx=tx, sites=sites,
                            powers=powers, trend=trend, grid=grid, grid_delta=delta)
    return dict(task=row['task'], assigned=row['assigned'], tx=tx.tolist(),
                sites=sites, powers=powers, samples=[len(l['step']) for l in legs],
                links=len(grid)*len(sites), max_grid_delta=float(delta.max()),
                rescue=bool(int(row['assigned_rescue'])), shortest=rec['base'],
                optimal=rec['alt'], gap=rec['gap'], sha256=digest(dest))


def main(q,c,w,out):
    source = w/'report/tasks.csv'
    if digest(source)!='474a711565779cb3eae2a2a12501936fc809995cb6b532bab9bd53e4613aaac4':
        raise ValueError('unrecognized task assignment')
    with source.open() as handle:
        rows = list(csv.DictReader(handle))
    out.mkdir(parents=True,exist_ok=True)
    manifest = dict(total=estimate(rows), pilot=[], tasks_sha=digest(source))
    print(manifest['total'],flush=True)
    for row in choose(rows):
        item=export(q,c,w,out,row)
        manifest['pilot'].append(item)
        print(item['task'],item['samples'],item['links'],item['max_grid_delta'],flush=True)
    with (out/'manifest.json').open('x') as handle:
        json.dump(manifest,handle,indent=2,allow_nan=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ['q','c','w','out']:
        parser.add_argument(key,type=Path)
    main(**vars(parser.parse_args()))
