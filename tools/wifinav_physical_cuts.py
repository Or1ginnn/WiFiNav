"""Cache the 3-D metres spent in each nearest radio cell, independent of APs.

Each returned row is oriented from edges[i,0] to edges[i,1]. Traverse its
slices backwards on the reverse edge, including the cell order for handoff.
Use the same host_intervals ABI, sorting and dust policy as wifinav_chords.
"""
from functools import lru_cache
import math
import os
from pathlib import Path

import numpy as np

from wifinav_chords import DUST, Engine, K, candidates, envelope, intervals

DEFAULT = Path('runtime/diagnostics/wifinav_position_20261218/base01/segments.so')
BLOCK = 16384


@lru_cache(maxsize=2)
def _engine(path):
    return Engine(path, False)


def _sites(tree, a, b):
    """Bound candidate sets for short edges, with no per-edge Python loop.

    For any nearest site on the chord, its distance to the midpoint is at
    most the midpoint's nearest distance plus the chord length. Also, each
    half-chord lies within length/2 of an endpoint. Using the nearer endpoint's
    nearest site gives a second bound of max(endpoint errors) + length.
    A prefix of k nearest sites is sufficient if its last distance exceeds
    either bound. Long chords and unresolved bounds use the reference hull.
    """
    center = (a+b)*.5
    length = np.linalg.norm(b-a,axis=1)
    near = np.maximum(tree.query(a)[0], tree.query(b)[0])
    result = np.full((len(a), K), -1, np.int32)
    pending = np.flatnonzero(length <= .1)
    for k in (8, K):
        if not len(pending):
            break
        d, ids = tree.query(center[pending], k=k)
        r = length[pending] + np.minimum(near[pending],d[:,0]) + 1.e-9
        ok = d[:,-1] > r
        result[pending[ok],:k] = np.where(d[ok] <= r[ok,None],ids[ok],-1)
        pending = pending[~ok]
    return result


def _block(engine, p, edges, tree, sites):
    u,v = p[edges[:,0]],p[edges[:,1]]
    length = np.linalg.norm(v-u,axis=1)
    if not np.isfinite(length).all() or np.any(length <= 0):
        raise ValueError('invalid navigation chord')
    a,b = u[:,::2].copy(), v[:,::2].copy()
    rev = (a[:,0] > b[:,0]) | ((a[:,0]==b[:,0]) & (a[:,1] > b[:,1]))
    a[rev],b[rev] = b[rev],a[rev]
    group = _sites(tree,a,b)
    present = group >= 0
    offsets = np.zeros(len(edges)+1,np.int32)
    np.cumsum(present.sum(1),out=offsets[1:])
    ids = group[present]
    seg = np.ascontiguousarray(np.column_stack((a,b)))
    count = np.empty(len(edges),np.int32)
    key = np.empty((len(edges),K),np.int32)
    width = np.zeros(key.shape,np.float64)
    arrays = seg,sites,offsets,ids,count,key,width
    if engine.fn(len(edges),len(sites),*(x.ctypes.data for x in arrays)):
        raise ValueError('host_intervals failed')
    # The reference resolves dust by assigning all residual length to the
    # largest interval in canonical direction, then reverses if necessary.
    keep = width > DUST
    native_n = keep.sum(axis=1)
    ordinary = (count > 0) & (count==native_n)
    if np.any((count<=0) & (np.diff(offsets)>0)):
        raise ValueError('missing native intervals')
    counts = native_n.copy()
    fallback = []
    for h in np.flatnonzero(~ordinary):
        if count[h] > 0:
            pairs = list(zip(key[h,:count[h]],width[h,:count[h]]))
        else:
            ids_ref = candidates(tree,a[h],b[h])
            pairs = envelope(a[h],b[h],ids_ref,sites)
        parts = intervals(pairs,math.dist(u[h],v[h]),rev[h])
        counts[h] = len(parts)
        fallback.append((h,parts))
    ends = np.cumsum(counts,dtype=np.int64)
    flat_ids = np.empty(ends[-1],np.int32)
    flat_d = np.empty(ends[-1],np.float64)
    rows,cols = np.nonzero(keep & ordinary[:,None])
    dest = ends[rows]-np.where(rev[rows],1+cols,counts[rows]-cols)
    flat_ids[dest] = key[rows,cols]
    flat_d[dest] = width[rows,cols]*length[rows]
    for h,parts in fallback:
        sl = slice(ends[h]-counts[h],ends[h])
        flat_ids[sl],flat_d[sl] = zip(*parts)
    total = np.add.reduceat(flat_d,ends-counts)
    if not np.all(np.abs(total-length)<1.e-8) or np.any(flat_d<=0):
        raise ValueError('uncovered navigation chord')
    return counts,flat_ids,flat_d


def cuts(p, edges, tree):
    """Return CSR offsets (int64), cell IDs (int32), 3-D lengths (float64)."""
    p = np.asarray(p,np.float64)
    edges = np.asarray(edges,np.int64)
    sites = np.ascontiguousarray(tree.data,np.float64)
    if (p.ndim!=2 or p.shape[1]!=3 or sites.ndim!=2 or sites.shape[1]!=2
            or not 0<len(sites)<2**31 or edges.shape!=(len(edges),2)
            or np.any(edges[:,0]>=edges[:,1]) or np.any(edges<0) or np.any(edges>=len(p))):
        raise ValueError('expected ascending, valid endpoint pairs and horizontal sites')
    offsets = np.zeros(len(edges)+1,np.int64)
    if not len(edges):
        return offsets,np.empty(0,np.int32),np.empty(0,np.float64)
    engine = _engine(str(Path(os.environ.get('WIFINAV_SEGMENTS_SO',DEFAULT)).resolve()))
    ids,dist = [],[]
    for start in range(0,len(edges),BLOCK):
        n,ix,d = _block(engine,p,edges[start:start+BLOCK],tree,sites)
        offsets[start+1:start+1+len(n)] = n
        ids.append(ix)
        dist.append(d)
    np.cumsum(offsets,out=offsets)
    return offsets,np.concatenate(ids),np.concatenate(dist)
