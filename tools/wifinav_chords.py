"""Orientation-invariant integration for offline WiFiNav 2 cm routes."""
import ctypes as ct
import math
import subprocess
from collections import Counter
from pathlib import Path

import numpy as np

from check_wifinav_cell_boundaries import spans
from wifinav_grid2 import require
from wifinav_continuous import connect

K = 32
# A dimensionless bound on chord fractions, not a change to either dBm threshold.
DUST = 16 * np.finfo(float).eps
SOURCE = Path(__file__).with_suffix('.cu')


def build(dst, gpu):
    args = (['nvcc','-arch=sm_86','--fmad=false','-Xcompiler','-fPIC,-ffp-contract=off']
            if gpu else ['c++','-x','c++','-fPIC','-ffp-contract=off'])
    subprocess.run(args+['-std=c++14','-O3','-shared',str(SOURCE),'-o',str(dst)],check=True)


def intervals(pairs, length, reverse):
    # Drop only machine-roundoff slivers, keeping true short edges and
    # conserving length. Always allocate roundoff in the canonical direction.
    kept = [(db,w*length) for db,w in pairs if w>DUST]
    if len(kept)!=len(pairs) and kept:
        j = max(range(len(kept)),key=lambda i:kept[i][1])
        kept[j] = (kept[j][0],length-math.fsum(d for i,(_,d) in enumerate(kept) if i!=j))
    if not kept or abs(math.fsum(d for _,d in kept)-length)>=1.e-8:
        raise ValueError('uncovered chord')
    if reverse:
        kept.reverse()
    return kept


def candidates(tree, a, b):
    # Split only the spatial query. A nearest site anywhere on a piece lies
    # within nearest(midpoint) + piece length. Integrate on the original chord.
    n = max(1,math.ceil(math.dist(a,b)/.05))
    mid = a+((np.arange(n)+.5)/n)[:,None]*(b-a)
    radii = tree.query(mid)[0]+math.dist(a,b)/n+1e-9
    return sorted({int(i) for row in tree.query_ball_point(mid,radii) for i in row})


def envelope(a,b,ids,sites):
    return list(spans(a.tolist(),b.tolist(),[(i,float(sites[i,0]),float(sites[i,1])) for i in ids]))


def canonical(p, edges):
    ij = np.sort(np.asarray(edges,dtype=np.int64),axis=1)
    u,v = p[ij[:,0]][:,[0,2]],p[ij[:,1]][:,[0,2]]
    rev = (u[:,0]>v[:,0]) | ((u[:,0]==v[:,0]) & (u[:,1]>v[:,1]))
    u[rev],v[rev]=v[rev],u[rev]
    return ij,u,v,rev


def cpu_cells(p,edges,tree,db):
    # Independent evaluation from actual route coordinates, even for CUDA jobs.
    if not len(edges):
        return {}
    ij,u,v,rev=canonical(p,edges)
    out={}
    for (i,j),a,b,r in zip(ij,u,v,rev):
        ids=candidates(tree,a,b)
        pairs=[(float(db[k]),w) for k,w in envelope(a,b,ids,tree.data)]
        out[int(i),int(j)]=intervals(pairs,math.dist(p[i],p[j]),r)
    return out


class Engine:
    def __init__(self,lib,gpu):
        self.gpu=gpu
        library=ct.CDLL(str(lib))
        self.fn=library.device_intervals if gpu else library.host_intervals
        self.fn.argtypes=[ct.c_int,ct.c_int]+[ct.c_void_p]*7
        self.fn.restype=ct.c_int
        self.count=Counter()

    def batch(self,p,edges,tree,db):
        ij,u,v,rev=canonical(p,edges)
        mid=(u+v)*.5
        d=np.linalg.norm(v-u,axis=1)
        radii=tree.query(mid)[0]+d+1e-9
        # Bound memory for long visibility edges.
        groups=tree.query_ball_point(mid,np.where(d>.06,0.,radii))
        for i in np.flatnonzero(d>.06):
            groups[i]=candidates(tree,u[i],v[i])
        offsets=np.zeros(len(ij)+1,dtype=np.int32)
        np.cumsum([len(row) for row in groups],out=offsets[1:])
        require(np.all(np.diff(offsets)>0),'empty segment')
        ids=np.fromiter((k for row in groups for k in row),np.int32,count=int(offsets[-1]))
        seg=np.ascontiguousarray(np.column_stack((u,v)),dtype=np.float64)
        sites=np.ascontiguousarray(tree.data,dtype=np.float64)
        counts=np.empty(len(ij),np.int32)
        keys=np.empty((len(ij),K),np.int32)
        widths=np.empty(keys.shape,np.float64)
        arrays=(seg,sites,offsets,ids,counts,keys,widths)
        err=self.fn(len(ij),len(sites),*(x.ctypes.data for x in arrays))
        require(err==0,'CUDA interval error '+str(err))
        self.count['native']+=int((counts>0).sum())
        self.count['overflow']+=int((counts<0).sum())
        for h,((i,j),num) in enumerate(zip(ij.tolist(),counts.tolist())):
            if num<0:
                values=envelope(u[h],v[h],groups[h],sites)
            else:
                values=zip(keys[h,:num].tolist(),widths[h,:num].tolist())
            pairs=[(float(db[k]),w) for k,w in values]
            yield i,j,intervals(pairs,math.dist(p[i],p[j]),rev[h])

    def extend(self,graph,points,field,edges,blocked,recovery):
        for j in range(0,len(edges),16384):
            batch=[e for e in edges[j:j+16384] if e not in blocked]
            if batch:
                for u,v,pairs in self.batch(points,batch,field.tree,field.db):
                    connect(graph,u,v,pairs,recovery)


def install(engine):
    # Dedicated route process only. Initial graph goes to the GPU. During
    # search and final replay use the same canonical direction on the CPU.
    import check_wifinav_cell_boundaries as boundary
    import wifinav_nav2 as nav
    import wifinav_continuous_audit as audit
    boundary.cells=nav.cells=audit.cells=cpu_cells
    if engine is not None:
        nav.extend=engine.extend
