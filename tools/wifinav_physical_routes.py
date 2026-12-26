"""AP47 geometric references with a directed, hysteretic radio-aware optimum."""
import argparse
import ctypes as ct
from functools import lru_cache
from itertools import product
import json
import math
import os
from pathlib import Path
import time

import numpy as np
from scipy.spatial import cKDTree

from wifinav_physical_cuts import cuts
from wifinav_physical_graph import digest, load_floor
from wifinav_recovery import peak
from wifinav_trade import TIE, offset

LAYOUTS = list(product([0,9,15,21],repeat=3))[1:]
MANIFEST = '803875f9fc5ddb750c454100f367db1f5722268ec939408d293d82dcf0af38af'
SWEEP = 'ca7e12ddd9c357b9bef030cfdca0d3db64e3b3a3192c2e711a5db9ee808ebdd4'
EPS = 1.e-9


def code(powers):
    return ''.join(f'{i:02d}' for i in powers)


def library(path):
    lib = ct.CDLL(str(path.resolve()))
    addr = ct.c_void_p
    lib.make_graph.argtypes = [ct.c_int]*5+[addr]*6
    lib.make_graph.restype = addr
    lib.solve_path.argtypes = [addr,addr,ct.c_double,ct.c_double,ct.c_int,addr,addr,addr]
    lib.solve_path.restype = ct.c_int
    lib.delete_graph.argtypes = [addr]
    lib.delete_graph.restype = None
    lib.block_edge.argtypes = [addr,ct.c_int]
    lib.block_edge.restype = None
    return lib


class Graph:
    def __init__(self, lib, p, e, parts, gains, start, goal):
        self.lib = lib
        values = (p,e,*parts,gains)
        self.data = [np.ascontiguousarray(a,t) for a,t in zip(values,
                     [np.float64,np.int32,np.int64,np.int32,np.float64,np.float64])]
        p,e,o,i,d,g = self.data
        if (p.shape!=(len(p),3) or e.shape!=(len(e),2) or o.shape!=(len(e)+1,)
                or i.ndim!=1 or o[0]!=0 or o[-1]!=len(i) or np.any(o[1:]<=o[:-1])
                or not np.isfinite(d).all() or i.shape!=d.shape or g.ndim!=2 or g.shape[0]!=3
                or not 0<=start<len(p) or not 0<=goal<len(p) or start==goal):
            raise ValueError('invalid graph')
        self.ptr = lib.make_graph(len(p),len(e),g.shape[1],start,goal,*(a.ctypes.data for a in self.data))
        if not self.ptr:
            raise ValueError('failed graph construction')
        self.out = np.empty(len(p),np.int32)

    def solve(self, power, base, budget):
        power = np.asarray(power,np.float64,order='C')
        if power.shape!=(3,) or not np.isfinite(power).all() or not power.any():
            raise ValueError('invalid layout')
        stats = np.zeros(3)
        bound = base['cost']-TIE if base['peak']<=2.+EPS else math.inf
        # A relaxed walk may revisit a radio boundary just to force a switch
        # or to reset a weak run. Track only coordinates that actually conflict.
        flags = None
        tracked = set()
        while True:
            num = self.lib.solve_path(self.ptr,power.ctypes.data,min(2.,base['peak']),bound,budget,
                                      self.out.ctypes.data,stats.ctypes.data,
                                      None if flags is None else flags.ctypes.data)
            if num==-5:
                raise RuntimeError('native solver exception')
            path = self.out[:max(0,num)].copy()
            if num<=0:
                return num,path,stats
            coords = np.round(self.data[0][path,::2],6)
            unique, count = np.unique(coords,axis=0,return_counts=True)
            if len(unique)==num:
                return num,path,stats
            if flags is None:
                flags = np.zeros(len(self.out),np.uint64)
                positions = np.round(self.data[0][:,::2],6)
            for xy in unique[count>1]:
                if len(tracked)>=64:
                    return -4,path,stats
                if tuple(xy) in tracked:
                    raise AssertionError('revisited a blocked coordinate')
                flags[(positions==xy).all(1)] = 1<<len(tracked)
                tracked.add(tuple(xy))

    def close(self):
        if self.ptr:
            self.lib.delete_graph(self.ptr)
            self.ptr = None


def values(gains, power):
    db = gains + np.where(np.asarray(power)>0,power,-np.inf)[:,None]
    best = db.argmax(0)
    selected = np.empty(len(best),np.int32)
    current = best[0]
    for j,candidate in enumerate(best):
        if candidate != current and db[candidate,j]-db[current,j]>=3.:
            current = candidate
        selected[j] = current
    return db[selected,np.arange(len(best))], int(np.count_nonzero(np.diff(selected)))


def metric(parts, gain, valid, powers):
    points,ids,d = parts
    v,hops = values(gain[:,ids],powers)
    bad = v < -75.
    exposed = float(d[bad].sum())
    length = float(d.sum())
    depth = float(d@np.clip((-75.-v)/10.,0.,1.))
    return dict(length=length,exposed=exposed,peak=peak(points,bad,d) if exposed else 0.,
                cost=length+exposed+depth,mean_dbm=float(d@v/length),hops=hops,
                masked=float(d[~valid[ids]].sum()))


def strict(a,b,gap):
    return bool(b['peak']<=2+EPS and gap>=.20 and
                (a['peak']>2+EPS or a['exposed']-b['exposed']>=.50))


def task(base, added, tree, gain, valid, lib, check, budget, only=None):
    from wifinav_spatial import pieces
    from wifinav_potential import simple
    p,e,blocks = base
    u,extra,line = added
    points = np.vstack([p,u])
    native = points[line]
    baseline = pieces(native,tree)
    if not (line[0]==len(p) and line[-1]==len(points)-1):
        raise ValueError('endpoint mismatch')
    graph = None
    results = {}
    routes = []
    known = {}

    @lru_cache(None)
    def legal_local(a,b):
        if b<len(p):
            return check(a,b)
        return check(a,b,points)

    def make_graph():
        off,ids,d = blocks
        ex,idx,length = cuts(points,extra,tree)
        return Graph(lib,points,np.vstack([e,extra]),
                     (np.r_[off,ex[1:]+off[-1]],np.r_[ids,idx],np.r_[d,length]),
                     gain,int(line[0]),int(line[-1]))

    try:
        for powers in LAYOUTS:
            if only is not None and code(powers) not in only:
                continue
            a = metric(baseline,gain,valid,powers)
            rec = dict(state='same',base=a,strict=False,gap=0.,path=-1,masked=a['masked']>0)
            results[code(powers)] = rec
            if not a['exposed']:
                continue
            if graph is None:
                graph = make_graph()
            while True:
                num,alt,stats = graph.solve(powers,a,budget)
                rec.update(mode=int(stats[1]),labels=int(stats[2]))
                if num<=0:
                    rec['state'] = {-3:'same',0:'over',-2:'budget',-4:'loop'}[num]
                    if num==0 and a['peak']<=2.+EPS:
                        raise ValueError('lost feasible reference')
                    break
                if line[0]!=alt[0] or line[-1]!=alt[-1]:
                    raise ValueError('endpoint changed')
                key = alt.tobytes()
                if key not in known:
                    bad = [(i,j) for x,y in zip(alt,alt[1:])
                           for i,j in [(int(min(x,y)),int(max(x,y)))] if not legal_local(i,j)]
                    if bad:
                        edges = graph.data[1]
                        for i,j in bad:
                            edge, = np.flatnonzero((edges[:,0]==i)&(edges[:,1]==j))
                            lib.block_edge(graph.ptr,int(edge))
                        continue
                    xyz = points[alt]
                    ok = simple(xyz[:,::2])
                    gap = offset(native[:,::2],xyz[:,::2])[1]
                    known[key] = len(routes),ok,gap,pieces(xyz,tree)
                    routes.append(alt.tolist())
                ix,ok,gap,parts = known[key]
                b = metric(parts,gain,valid,powers)
                if (abs(b['cost']-stats[0])>TIE or b['peak']>min(2.,a['peak'])+EPS
                        or b['length']<a['length']-TIE or
                        (a['peak']<=2.+EPS and b['cost']>=a['cost']-TIE+1.e-10)):
                    raise ValueError(('reference replay mismatch',powers,a,b,stats.tolist()))
                rec.update(state='change' if ok else 'loop',alt=b,gap=gap,path=ix,
                           masked=bool(a['masked'] or b['masked']))
                rec['strict'] = ok and not rec['masked'] and strict(a,b,gap)
                break
    finally:
        if graph:
            graph.close()
    return dict(layouts=results,paths=routes,base_ids=line.tolist())


def run(args):
    from wifinav_position import sources,scene
    from wifinav_v2_routes import legal
    key = args.floor
    dest = args.out/'solved'/(key+'.json')
    if dest.exists():
        raise FileExistsError(dest)
    tic = time.monotonic()
    def verified(file,pin):
        if digest(file)!=pin:
            raise ValueError(file)
        return json.loads(file.read_text())
    m = verified(args.graph/'manifest.json',MANIFEST)
    sweep = verified(args.quality/'sweep.json',SWEEP)
    verdict = verified(args.quality/'quality.json',sweep['quality_sha'])
    inp = verified(args.quality/'input.json',verdict['input_sha'])[key]
    gps = args.graph/(key+'.npz')
    if digest(gps)!=m['files'][key]['sha'] or digest(inp['grid'])!=inp['sha']:
        raise ValueError('bad graph or grid')
    xyz = np.load(inp['grid'])
    p,e,tasks = load_floor(args.graph,key)
    if sorted(tasks)!=sorted(verdict['decisions'][key]['kept']):
        raise ValueError('graph cohort')
    fields = args.fields/'fields'/(key+'.npz')
    with np.load(fields,allow_pickle=False) as z:
        gain,valid = z['gains'],z['valid']
        if (str(z['sweep_sha'])!=SWEEP or str(z['grid_sha'])!=inp['sha'] or
                z['sites'].tolist()!=sweep['sites'][key] or gain.shape!=(3,len(p))
                or not np.isfinite(gain).all() or valid.dtype!=bool or valid.shape!=(len(p),)):
            raise ValueError('unexpected field')
    mask = json.loads((args.quality/'valid_cells.json').read_text())
    if digest(args.quality/'valid_cells.npz')!=mask['mask_sha'] or mask['quality_sha']!=sweep['quality_sha']:
        raise ValueError('quality mask mismatch')
    with np.load(args.quality/'valid_cells.npz') as masks:
        if not np.array_equal(valid,masks[key]):
            raise ValueError('field grid mask changed')
    g,finder,nav = scene(sources()[0][key])
    if nav not in inp['files'].values():
        raise ValueError('mismatched navmesh')
    y = g['floors'][key.split('.')[1]]['y']
    tol = g['config']['floor_tolerance_m']
    @lru_cache(None)
    def check_shared(a,b):
        return legal(finder,p[a],p[b],y,tol)
    def check(a,b,pts=None):
        return check_shared(a,b) if pts is None else legal(finder,pts[a],pts[b],y,tol)
    tree = cKDTree(xyz[:,::2])
    blocks = cuts(p,e,tree)
    lib = library(args.out/'search.so')
    result = dict(key=key,field_sha=digest(fields),graph_sha=digest(gps),source=SWEEP,
                  sites=sweep['sites'][key],budget=args.budget,tasks={})
    retry = None
    if args.retry is not None:
        previous = args.retry/'solved'/(key+'.json')
        retry = json.loads(previous.read_text())
        if any(retry[k]!=result[k] for k in ('key','field_sha','graph_sha','source','sites')):
            raise ValueError('mismatched retry')
        result['previous_sha'] = digest(previous)
        if args.patch:
            patch = args.patch/'solved'/(key+'.json')
            if patch.exists():
                partial = json.loads(patch.read_text())
                if partial['previous_sha'] != result['previous_sha']:
                    raise ValueError('bad first retry')
                result['patch_sha'] = digest(patch)
                for tid,row in partial['tasks'].items():
                    retry['tasks'][tid]['layouts'].update(row['layouts'])
    for j in sorted(tasks,key=int):
        only = None
        if retry is not None:
            only = [l for l,v in retry['tasks'][j]['layouts'].items() if v['state'] in ('budget','loop')]
            if not only:
                continue
        points = np.vstack((p,tasks[j][0]))
        if points[tasks[j][2],::2].tolist()!=inp['paths'][j]:
            raise ValueError('geometry changed')
        row = task((p,e,blocks),tasks[j],tree,gain,valid,lib,check,args.budget,only)
        result['tasks'][j] = row
        print(key,j,len(row['paths']),sum(v['strict'] for v in row['layouts'].values()),
              round(time.monotonic()-tic,2),flush=True)
    tmp = dest.with_suffix('.tmp.'+str(os.getpid()))
    tmp.write_text(json.dumps(result,sort_keys=True,allow_nan=False,separators=(',',':'))+'\n')
    os.link(tmp,dest)
    tmp.unlink()
    print('verified',key,len(tasks),round(time.monotonic()-tic,2),flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('quality','graph','fields','out'):
        parser.add_argument(name,type=Path)
    parser.add_argument('floor')
    parser.add_argument('--budget',type=int,default=600000)
    parser.add_argument('--retry',type=Path,help='previous output root, only rerun budget cases')
    parser.add_argument('--patch',type=Path,help='partial response to an earlier budget pass')
    run(parser.parse_args())
