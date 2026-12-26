"""Reprice returned node sequences and check them against the original NavMesh."""
import argparse
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from wifinav_physical_graph import load_floor, digest
from wifinav_physical_summary import CODES, PINS, read
from wifinav_position import sources, scene
from wifinav_potential import simple
from wifinav_recovery import score
from wifinav_spatial import pieces
from wifinav_trade import price, offset
from wifinav_v2_routes import legal


def verify(args):
    name = args.floor
    graph = read(args.graph/'manifest.json',PINS['graph'])['files'][name]
    field = read(args.fields/'manifest.json',PINS['fields'])['floors'][name]
    r = json.loads((args.results/'solved'/(name+'.json')).read_text())
    field_path = args.fields/'fields'/(name+'.npz')
    if (digest(field_path)!=field['sha'] or digest(args.graph/(name+'.npz'))!=graph['sha']
            or field['sha']!=r['field_sha'] or graph['sha']!=r['graph_sha']):
        raise ValueError(name)
    with np.load(field_path) as z:
        gains, valid = z['gains'], z['valid']
    grid = sources()[0][name]
    xyz = np.load(grid_path(grid,name))
    tree = cKDTree(xyz[:,::2])
    p,e,overlay = load_floor(args.graph,name)
    g, finder, _ = scene(grid)
    y,tol = g['floors'][name.split('.')[1]]['y'],g['config']['floor_tolerance_m']
    @lru_cache(None)
    def ok(a,b):
        return legal(finder,p[a],p[b],y,tol)
    seen = Counter()
    largest = 0.
    for tid,t in r['tasks'].items():
        u,extra,base = overlay[tid]
        pts = np.vstack([p,u])
        if base.tolist()!=t['base_ids']:
            raise ValueError('reference drift')
        @lru_cache(None)
        def chord(a,b):
            return ok(a,b) if b<len(p) else legal(finder,pts[a],pts[b],y,tol)
        @lru_cache(None)
        def cuts(which):
            path = base if which<0 else np.asarray(t['paths'][which])
            if path[0]!=base[0] or path[-1]!=base[-1] or any(
                    not chord(int(min(a,b)),int(max(a,b))) for a,b in zip(path,path[1:])):
                raise ValueError('navigation edge failed validation')
            walk = pts[path]
            if which>=0 and not simple(walk[:,::2]):
                raise ValueError('not a simple walk')
            gap = offset(pts[base,::2],walk[:,::2])[1] if which>=0 else 0.
            seen['paths']+=1
            return pieces(walk,tree),gap
        for code,a in t['layouts'].items():
            powers = CODES[code]
            seen[a['state']]+=1
            for side in (['base','alt'] if a['state']=='change' else ['base']):
                parts,gap = cuts(-1 if side=='base' else a['path'])
                x,idx,ds = parts
                db = gains[:,idx]+np.asarray(powers)[:,None]
                db[np.array(powers)==0] = -np.inf
                best = db.argmax(0)
                # A different receiver becomes eligible only at a >=3 dB lead.
                switch = db[best,np.arange(len(ds))]-db
                active = int(best[0])
                service = np.empty(len(ds),dtype=int)
                start = count = 0
                while True:
                    candidates = np.flatnonzero(switch[active,start:]>=3.)
                    if not len(candidates):
                        service[start:]=active
                        break
                    end = start+int(candidates[0])
                    service[start:end]=active
                    active = best[end]
                    start = end
                    count += 1
                values = db[service,np.arange(len(ds))]
                replay = score((x,np.arange(len(ds)),ds),values,np.zeros(len(ds),bool))
                target = a[side]
                errs = [abs(replay[k]-target[k]) for k in ('peak','length','exposed')]
                errs.extend([abs(price(zip(values,ds))-target['cost']),
                             abs(float(np.average(values,weights=ds))-target['mean_dbm']),
                             abs(ds[~valid[idx]].sum()-target['masked']),abs(count-target['hops'])])
                if side=='alt':
                    errs.append(abs(gap-a['gap']))
                largest = max(largest,max(errs))
                if largest>1.e-7:
                    raise ValueError((name,tid,code,errs))
    out = dict(counts=seen,max_error=largest,solved_sha=digest(args.results/'solved'/(name+'.json')))
    (args.results/'checks'/(name+'.json')).write_text(json.dumps(out,sort_keys=True)+'\n')
    print(name,out,flush=True)


def grid_path(grid,name):
    from wifinav_position import BASE
    p = BASE/'grids'/(name+'.npy')
    if digest(p)!=grid['grid']:
        raise ValueError('grid changed')
    return p


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('graph','fields','results'):
        p.add_argument(key,type=Path)
    p.add_argument('floor')
    verify(p.parse_args())
