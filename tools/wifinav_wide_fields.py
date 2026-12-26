"""AP placement search. Reuse the approved 5 cm grid, 3D overlays and site quality."""
import argparse
import json
from functools import lru_cache
from pathlib import Path
import math
import multiprocessing
import time

import numpy as np
import wifinav_scene_sweep as sweep
from wifinav_physical_fields import source, surfaces, publish, checked, sha, load


def expand(record, allowed):
    xy = {i: np.asarray(record['sites'][i])[::2] for i in allowed}
    chosen = [record['anchor']]
    remain = set(xy)-set(chosen)
    near = {k:math.inf for k in remain}
    while remain and len(chosen)<48:
        for k in remain:
            near[k] = min(near[k], np.linalg.norm(xy[k]-xy[chosen[-1]]))
        i = max(remain,key=lambda k:(near[k],-int(k)))
        chosen.append(i)
        remain.remove(i)
    return chosen


@lru_cache(maxsize=1)
def setup(q, original, key):
    old, quality, records = source(q)
    r = records[key]
    sites = expand(r,quality['decisions'][key]['usable_sites'])
    if sites[:3]!=old['sites'][key]:
        raise ValueError('previous positions changed')
    folder = original/('wave%02d'%r['wave'])/'screen'
    pool = load(folder/'pool.json')
    job = pool['jobs'][key+'.'+r['anchor']]
    grid = np.load(checked(folder/(key+'.npy'),job['rx']))
    if grid.shape!=(job['n'],3) or pool['floors'][key]['rx2']!=r['sha']:
        raise ValueError(key)
    return r,sites,grid,job['rx']


@lru_cache(maxsize=1)
def context(q,orig,key):
    r,sites,grid,_ = setup(q,orig,key)
    scene,labels,convert,_,files = surfaces(q,key.split('.')[0])
    if files!=r['files']:
        raise ValueError('changed 3D source')
    return scene,labels,convert([r['sites'][j] for j in sites],1.6),convert(grid,.6)


def calc(scene, labels, tx, rx, probes):
    if probes not in (24,48,192):
        raise ValueError('probe count')
    original = sweep.PROBES
    try:
        sweep.PROBES = probes
        return np.concatenate([sweep.gains(scene,labels,tx,rx[i:i+5120]) for i in range(0,len(rx),5120)])
    finally:
        sweep.PROBES = original


def run_job(args):
    q,orig,w,key,j,probes = args
    target = w/'tiles'/f'{key}.{j}.npz'
    if not target.exists():
        scene,tags,tx,rx = context(q,orig,key)
        result = calc(scene,tags,tx[j],rx,probes)
        _,sites,_,pin = setup(q,orig,key)
        publish(target, values=result, site=sites[j], pin=pin, probes=probes)
    return key,j


def build(q, orig, w, key, probes):
    r,sites,grid,pin = setup(q,orig,key)
    g = np.empty((len(sites),len(grid)),dtype=float)
    for j,site in enumerate(sites):
        with np.load(w/'tiles'/f'{key}.{j}.npz') as z:
            if str(z['site'])!=site or str(z['pin'])!=pin or int(z['probes'])!=probes:
                raise ValueError('stale coarse part')
            g[j] = z['values']
    if not np.isfinite(g).all():
        raise ValueError('invalid gains')
    publish(w/'coarse'/(key+'.npz'), gains=g, sites=sites, xy=grid[:,::2], pin=pin,
            probes=probes, grid_sha=r['sha'], freq=sweep.FREQ)


def main(q, original, w, workers, probes):
    start=time.monotonic()
    old,quality,records=source(q)
    queue,remaining,meta=[],{},{}
    for d in ['tiles','coarse']:
        (w/d).mkdir(exist_ok=True,parents=True)
    for k in sorted(old['sites'],key=lambda k:records[k]['n']):
        r,sites,grid,pin=setup(q,original,k)
        n=len(sites)
        meta[k]=dict(sites=sites,cells=len(grid),pin=pin,grid_sha=r['sha'],
                     tasks=quality['decisions'][k]['kept'],layouts=n*3+n*(n-1)//2*9)
        file=w/'coarse'/(k+'.npz')
        if file.exists():
            with np.load(file) as data:
                if (data['sites'].tolist()!=sites or str(data['pin'])!=pin or
                        int(data['probes'])!=probes or data['gains'].shape!=(n,len(grid))):
                    raise ValueError(k)
            continue
        remaining[k]=n
        queue.extend((q,original,w,k,j,probes) for j in range(n))
    out=w/'inventory.json'
    report=dict(floors=meta,quality_sha=sha(q/'quality.json'),probes=probes,
                tasks=sum(len(r['tasks']) for r in meta.values()),
                trials=sum(len(r['tasks'])*r['layouts'] for r in meta.values()))
    if out.exists() and load(out)!=report:
        raise ValueError('changed inventory')
    if not out.exists():
        out.write_text(json.dumps(report,sort_keys=True)+'\n')
    print('inventory',len(queue),report['tasks'],report['trials'],probes,flush=True)
    with multiprocessing.get_context('spawn').Pool(workers) as pool:
        for i,(k,j) in enumerate(pool.imap_unordered(run_job,queue)):
            remaining[k]-=1
            if not remaining[k]:
                build(q,original,w,k,probes)
                print('complete',i+1,k,round(time.monotonic()-start,2),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['q','original','w']:
        p.add_argument(name,type=Path)
    p.add_argument('--workers',type=int,default=40)
    p.add_argument('--probes',type=int,default=24)
    main(**vars(p.parse_args()))
