"""Recheck the same map pairs on one unblocked 2 cm graph per Train floor."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from wifinav_dense_radio import FIRST, PIN, SOURCE, inputs
from wifinav_grid2 import ROOT, STEP, archive, checked, commit, coordinates, digest, load, write
from wifinav_detour import trace

from wifinav_spatial import pieces

REPORT='9626a7c71362e2902b2f28cc934b507ba1a8573bf6cec4cb56ba3d52dc81b9ce'


def edges(xyz,p):
    # All 8 neighbours, no diagonal cuts across blocked corners or missing cells.
    rc = np.rint((xyz[:,::2]-xyz[:,::2].min(axis=0))/STEP).astype(int)[:,::-1]+1
    ids = np.full(rc.max(axis=0)+2,-1,int)
    good = np.isfinite(p).all(axis=1)
    ids[tuple(rc[good].T)] = np.flatnonzero(good)
    r,c = rc[good].T
    a = ids[r,c]
    pairs=[]
    for dr,dc in [(0,1),(1,-1),(1,0),(1,1)]:
        b = ids[r+dr,c+dc]
        valid = b>=0
        if dr and dc:
            valid &= (ids[r+dr,c]>=0)&(ids[r,c+dc]>=0)
        pairs.append(np.column_stack((a[valid],b[valid])))
    e=np.vstack(pairs)
    dist=np.linalg.norm(p[e[:,0]]-p[e[:,1]],axis=1)
    keep=dist>1.e-9
    return e[keep],dist[keep]


def shortest(mat,s,t,valid):
    # Invalid Habitat edges are removed symmetrically, never to induce a detour.
    while True:
        d,pred=dijkstra(mat,indices=s,return_predecessors=True)
        if not np.isfinite(d[t]):
            raise ValueError(f'pair {s} -> {t} disconnected')
        line=trace(pred,s,t)
        bad=[(a,b) for a,b in zip(line,line[1:]) if not valid(a,b)]
        if not bad:
            assert abs(dijkstra(mat,indices=t)[s]-d[t])<1.e-7
            return line
        for a,b in bad:
            mat[a,b]=mat[b,a]=np.inf


def nav(info,g,fid):
    import habitat_sim
    from solve_objectnav_rssi_graph import navigation_mesh_path
    finder=habitat_sim.PathFinder()
    mesh=navigation_mesh_path(g)
    assert digest(Path(mesh))==info['mesh'] and finder.load_nav_mesh(str(mesh))
    return finder,g['floors'][fid]['y'],g['config']['floor_tolerance_m']


def geometry(args):
    from wifinav_v2_routes import legal
    from functools import lru_cache
    out,key,review=args
    info,g,fid,jobs=inputs(key)
    finder,y,tol=nav(info,g,fid)
    xyz=coordinates(dict(info,y=y))
    p=np.array([finder.snap_point(q) for q in xyz.astype('f')],float)
    p[(abs(p[:,1]-y)>tol)|(np.linalg.norm(p[:,::2]-xyz[:,::2],axis=1)>.025)]=np.nan
    e,w=edges(xyz,p)
    mat=csr_matrix((w,(e[:,0],e[:,1])),shape=(len(p),len(p)))
    mat=mat+mat.T
    tree=cKDTree(xyz[:,::2])
    good=np.flatnonzero(np.isfinite(p).all(axis=1))
    snapped=cKDTree(p[good,::2])
    @lru_cache(None)
    def valid(a,b):
        return legal(finder,p[a],p[b],y,tol)
    paths={}
    with np.load(checked(SOURCE/'geo'/(key+'.npz'),info['archive'])) as z:
        assert np.max(abs(z['ground']-xyz[:,::2]))<1.e-7
        pairs=range(1,len(info['probes'])+1) if key==FIRST else sorted(set(review.values()))
        pts=z['pts']
        offsets=z['offset']
        for n in pairs:
            link=info['probes'][n-1][0]
            j=link["line"]
            src=pts[offsets[j:j+2]+j]
            error,which=snapped.query(src)
            assert error.max()<1.e-6, (key,n,error)
            s,t=map(int,good[which])
            line=shortest(mat,s,t,valid)
            a,ix,d=pieces(p[line],tree)
            paths[n]=dict(line=line,rx=np.unique(ix).tolist(),length=float(d.sum()),
                          error=float(error.max()))
    folder=out/key
    folder.mkdir()
    coo=mat.tocoo()
    keep=(coo.row<coo.col)&np.isfinite(coo.data)
    ij=np.column_stack((coo.row[keep],coo.col[keep]))
    rec=dict(sha=archive(folder/'nav.npz',xyz=xyz,p=p,ij=ij),paths=paths,review=review,jobs=jobs)
    write(folder/'paths.json',rec)
    print(key,len(p),len(paths),review,flush=True)
    return key,digest(folder/'paths.json')


def prepare(out):
    out.mkdir()
    old=load(checked(SOURCE/'map02.json',REPORT))
    work=[(out,f['key'],{o['j']:o['pair']['id'] for o in f['options']}) for f in old['floors']]
    with ProcessPoolExecutor(6) as pool:
        files=dict(pool.map(geometry,work))
    write(out/'manifest.json',dict(commit=commit(),code=digest(Path(__file__)),source=PIN,
          report=REPORT,files=files))
    print(digest(out/'manifest.json'))


if __name__=='__main__':
    prepare(Path(sys.argv[1]))
