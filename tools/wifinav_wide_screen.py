"""Rank all eligible single/dual AP power combinations on a 5 cm field.

Only a proposal stage. Reuse previous geometry (ignoring all previous AP
assignments and scores), add geometrical via-point detours on the same
navigation graph, and independently replay the entire pool for every layout.
The 2 cm search still has to validate the proposals, including NavMesh
chords, the exact recovery rule, and masks. No label is generated here.
"""
import argparse
import ctypes as ct
from itertools import combinations, product
import json
import math
import os
from pathlib import Path
import time

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from wifinav_physical_graph import digest, load_floor

POWERS = (9,15,21)


def layouts(n):
    if not 1<=n<=49:
        raise ValueError('unexpected candidate count')
    single = [(i,p,-1,0) for i in range(n) for p in POWERS]
    double = [(i,p,j,q) for i,j in combinations(range(n),2) for p,q in product(POWERS,repeat=2)]
    return np.asarray(single+double,dtype=np.int32)


def sample(points,step=.025,mid=True):
    """Uniform arc-length interpolation. Use a separate sampling for gap."""
    u = np.r_[0.,np.cumsum(np.linalg.norm(np.diff(points,axis=0),axis=1))]
    if not (u[-1]>0 and np.isfinite(u[-1])):
        raise ValueError('degenerate polyline')
    n = math.ceil(u[-1]/step)
    d = u[-1]/n
    t = (np.arange(n)+.5)*d if mid else np.linspace(0,u[-1],n+1)
    return np.column_stack([np.interp(t,u,x) for x in points.T]),d


def navigation_tree(points):
    """Unattached off-mesh cells have NaN XYZ; preserve native graph IDs."""
    vertices = np.flatnonzero(np.isfinite(points).all(axis=1))
    if not len(vertices):
        raise ValueError('empty navigation grid')
    return cKDTree(points[vertices,::2]),vertices


def via_points(path,nav):
    """Select lateral probes and snap to nearby shared navigation vertices."""
    xy,_ = sample(path[:,::2],.10,False)
    mid = np.unique(np.linspace(0,len(xy)-1,7)[1:-1].round().astype(int))
    tang = xy[np.minimum(mid+2,len(xy)-1)]-xy[np.maximum(mid-2,0)]
    tangent = tang/np.maximum(np.linalg.norm(tang,axis=1,keepdims=True),1e-9)
    normal = tangent[:,::-1]*[-1.,1.]
    points = xy[mid]+np.array([.35,-.35,.75,-.75,1.40,-1.40])[:,None,None]*normal
    tree,vertices = nav
    d,idx = tree.query(points.reshape(-1,2))
    return list(dict.fromkeys(vertices[idx[d<.22]].tolist()))


def via_routes(p,e,extra,line,tree):
    """Connect both endpoints to each via point; discard retracing proposals.

    Shared and private edges already passed bidirectional no-sliding. Do not
    import any other task's overlay. Additional Habitat checks are reserved
    for exact routing, so none of these new paths count as certified hits.
    """
    via = via_points(p[line],tree)
    if not via:
        return
    a,b = int(line[0]),int(line[-1])
    length = np.linalg.norm(np.diff(p[line],axis=0),axis=1).sum()
    max_length = 1.4*length+1.5
    edges = np.vstack([e,extra])
    x,y = edges.T
    weights = np.linalg.norm(p[x]-p[y],axis=1)
    graph = csr_matrix((weights,(x,y)),shape=(len(p),len(p)))
    dist,prev = dijkstra(graph,directed=False,indices=[a,b],limit=max_length,
                         return_predecessors=True)
    def trace(j,v,stop):
        seq = []
        while v!=stop:
            seq.append(v)
            v = int(prev[j,v])
            if v<0 or len(seq)>len(p):
                raise ValueError('broken via point trace')
        return seq+[stop]
    for k in via:
        total = dist[0,k]+dist[1,k]
        if not length-1e-7<=total<=max_length:
            continue
        ids = trace(0,k,a)[::-1]+trace(1,k,b)[1:]
        if len(set(ids))==len(ids):
            yield ids


def pool(shared,edges,overlay,task,tree):
    u,extra,line = overlay
    p = np.vstack([shared,u])
    if line.tolist()!=task['base_ids']:
        raise ValueError('shortest path mismatch')
    # Freeze source and destination and deduplicate all previous walks.
    ids = dict.fromkeys([tuple(line)]+[tuple(v) for v in task['paths']])
    old = len(ids)-1
    for row in via_routes(p,edges,extra,line,tree):
        ids.setdefault(tuple(row))
    routes = []
    for row in ids:
        if (row[0]!=line[0] or row[-1]!=line[-1] or min(row)<0 or max(row)>=len(p)):
            raise ValueError('unexpected path endpoints')
        routes.append(p[list(row)])
    return routes,old


def pack(routes,tree,mask_tree,valid):
    base = cKDTree(sample(routes[0][:,::2],.01,False)[0])
    seq,ds,gaps,masked = [],[],[],[]
    for path in routes:
        xyz,step = sample(path)
        xy = xyz[:,::2]
        cells = tree.query(xy)[1]
        # Merge consecutive visits to the same 5 cm field cell only.
        cuts = np.r_[0,1+np.flatnonzero(np.diff(cells)),len(cells)]
        seq.append(cells[cuts[:-1]])
        ds.append(step*np.diff(cuts))
        gaps.append(float(base.query(sample(path[:,::2],.01,False)[0])[0].max()))
        masked.append(bool((~valid[mask_tree.query(xy)[1]]).any()))
    return (np.concatenate(seq),np.asarray(np.r_[0,np.cumsum(list(map(len,ds)))],np.int32),
            np.concatenate(ds),np.asarray(gaps,np.float64),np.asarray(masked,np.uint8))


def library(path):
    f = ct.CDLL(str(path.resolve())).wide_screen
    f.argtypes = [ct.c_int,ct.c_int]+[ct.c_void_p]*7
    f.restype = None
    return f


def score(lib,codes,gains,parts):
    ids,offsets,ds,gaps,masked = parts
    g = np.ascontiguousarray(gains[:,ids],dtype=np.float64)
    values = np.full(len(codes),np.nan)
    if (codes.shape!=(len(codes),4) or codes.dtype!=np.int32 or not codes.flags.c_contiguous
            or np.any(codes[:,0]<0) or codes[:,[0,2]].max()>=len(g)
            or len(offsets)!=len(gaps)+1 or offsets[0]!=0 or offsets[-1]!=len(ids)
            or len(ids)!=len(ds) or len(gaps)!=len(masked) or (np.diff(offsets)<=0).any()):
        raise ValueError('invalid native replay batch')
    lib(len(codes),len(gaps),*(a.ctypes.data for a in (codes,g,offsets,ds,gaps,masked,values)))
    if not np.isfinite(values).all() or (values<0).any():
        raise ValueError('bad replay')
    return values


def run(q,c,o,w,key):
    start = time.monotonic()
    out = w/'screen'/(key+'.npz')
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists():
        raise FileExistsError(out)
    field = w/'coarse'/(key+'.npz')
    with np.load(field,allow_pickle=False) as z:
        xy,gain,sites = z['xy'],z['gains'],z['sites'].astype(str)
    if (xy.shape!=(len(xy),2) or not np.isfinite(xy).all() or len(set(sites))!=len(sites)
            or gain.shape!=(len(sites),len(xy)) or not np.isfinite(gain).all()):
        raise ValueError('invalid coarse field')
    quality = json.loads((q/'quality.json').read_bytes())
    record = json.loads((q/'input.json').read_bytes())[key]
    kept = quality['decisions'][key]['kept']
    prev = o/'solved'/(key+'.json')
    old = json.loads(prev.read_bytes())
    if (old['key']!=key or set(kept)!=set(old['tasks'])
            or old['graph_sha']!=digest(c/(key+'.npz'))
            or digest(record['grid'])!=record['sha']):
        raise ValueError('previous route input mismatch')
    grid = np.load(record['grid'],allow_pickle=False)
    with np.load(q/'valid_cells.npz',allow_pickle=False) as z:
        valid = z[key]
    p,e,tasks = load_floor(c,key)
    if (set(tasks)!=set(kept) or valid.dtype!=bool or valid.shape!=(len(grid),)
            or len(grid)!=len(p)):
        raise ValueError('task or mask mismatch')
    tree,mask_tree,nav = cKDTree(xy),cKDTree(grid[:,::2]),navigation_tree(p)
    lib = library(w/'screen.so')
    codes = layouts(len(sites))
    ids = np.asarray(sorted(kept,key=int),dtype=str)
    scores = np.empty((len(codes),len(ids)),np.float32)
    pool_sizes = []
    for j,tid in enumerate(ids):
        routes,prior = pool(p,e,tasks[tid],old['tasks'][tid],nav)
        parts = pack(routes,tree,mask_tree,valid)
        pool_sizes.append([prior,len(routes)-1-prior])
        scores[:,j] = score(lib,codes,gain,parts)
    tmp = out.with_suffix('.tmp.'+str(os.getpid()))
    with tmp.open('xb') as f:
        np.savez(f,ids=ids,codes=codes,score=scores,key=key,sites=sites,pool_sizes=pool_sizes,
                 field_sha=digest(field),graph_sha=old['graph_sha'],prior_sha=digest(prev))
    os.replace(tmp,out)
    print(key,len(ids),len(codes),np.sum(pool_sizes,axis=0).tolist(),
          'proposed',int((scores>=1).any(0).sum()),round(time.monotonic()-start,2),flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('quality','graph','prior','out'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('floor')
    args = parser.parse_args()
    run(args.quality,args.graph,args.prior,args.out,args.floor)
