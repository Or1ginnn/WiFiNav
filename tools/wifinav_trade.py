"""Communication-aware, fixed-endpoint 2 cm map references. No task/model inputs."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
import math
from pathlib import Path
import sys
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from wifinav_chords import Engine,build
from wifinav_continuous import connect
from wifinav_dense_check import FULL,field,measure
from wifinav_dense_examples import NAV,read
from wifinav_dense_paths import nav
from wifinav_dense_radio import FIRST,inputs
from wifinav_detour import trace,obstacles,enclosed,sample
from wifinav_grid2 import load,write,commit,digest,ROOT
from wifinav_recovery import EPS,search,METRIC
from wifinav_spatial import pieces

SRC=ROOT/'runtime/diagnostics/wifinav_dense_20261217'
SPEC=dict(grid_m=.02,severe=-75,limit_m=2.,depth_scale_db=10.,recovery=METRIC,
          objective='length + severe metres + integrated clipped deficit',tie_m=1.e-7)
TIE=SPEC['tie_m']


def price(parts):
    """Price per metre is 1 above threshold, 2 to 3 below it."""
    return math.fsum(d*(1. if db>=-75 else 2.+min(1.,(-75-db)/10.)) for db,d in parts)


def evaluate(p,line,tree,db,u):
    r=measure(p,line,tree,db,u)
    _,ix,d=pieces(p[line],tree)
    vals=db[ix]
    assert not np.isnan(vals).any()
    bad=vals<-75
    depth=np.clip((-75.-vals)/10.,0.,1.)
    total=float(d@(1.+bad+depth))
    assert abs(total-price(zip(vals,d)))<TIE
    r.update(depth=float(d@depth),cost=total)
    return r


def offset(a,b):
    # Sample both polylines at <=1 cm. Subtract 1 cm to conservatively
    # bound point-to-polyline distance and between-sample movement.
    g,_=sample(a)
    q,t=sample(b)
    dist=cKDTree(g).query(q)[0]
    runs=np.flatnonzero(np.diff(np.r_[False,dist>=.51,False])).reshape(-1,2)
    return float(max((t[j-1]-t[i] for i,j in runs),default=0.)),float(dist.max())


def classify(p,centers,base,alt):
    a,b=[p[v['line']][:,::2] for v in (base,alt)]
    assert np.array_equal(a[[0,-1]],b[[0,-1]])
    run,gap=offset(a,b)
    islands=enclosed(a,b,centers)
    spatial=run>=1.
    crossing=spatial and bool(islands)
    recovered=base['low']>2.05 and alt['high']<=1.95
    savings=base['exposed']-alt['exposed']
    # Do not call threshold-preserving gains a rescued case.
    return dict(kind='channel' if crossing else 'separated' if spatial else 'local',
                islands=islands,span=run,max_gap=gap,rescue=recovered,
                obvious=crossing and recovered,
                material=spatial and alt['length']>base['length']+TIE and (recovered or savings>=.5 or base['low']-alt['high']>=.5))


class Network:
    def __init__(self,p,links,valid):
        self.p=p
        self.valid=valid
        self.adj=[[] for _ in p]
        self.cost={}
        for a,b,parts in links:
            connect(self.adj,a,b,parts,.05)
            self.cost[a,b]=self.cost[b,a]=price(parts)
        self.refresh()

    def refresh(self):
        edges=np.array(list(self.cost),int).reshape(-1,2)
        self.matrix=csr_matrix((list(self.cost.values()),tuple(edges.T)),shape=(len(self.p),)*2)

    def direction(self,s,t,cap):
        lower,pred=dijkstra(self.matrix,indices=t,return_predecessors=True)
        if not np.isfinite(lower[s]):
            return None
        line=trace(pred,t,s)[::-1]
        from wifinav_recovery import advance,segments
        tail,gap=0.,()
        for a,b in zip(line,line[1:]):
            _,d,runs,_=next(e for e in self.adj[a] if e[0]==b)
            tail,gap,peak=advance(tail,gap,segments(self.p[a],self.p[b],d,runs))
            if peak>cap+EPS:
                return search(self.adj,s,t,cap,self.p,prices=self.cost,lower=lower)
        return line,float(lower[s])

    def solve(self,s,t,cap):
        while True:
            result=self.direction(s,t,cap)
            if result is None:
                assert self.direction(t,s,cap) is None
                return None
            path,value=result
            reject=[(a,b) for a,b in zip(path,path[1:]) if not self.valid(a,b)]
            if not reject:
                reverse=self.direction(t,s,cap)
                assert reverse and abs(value-reverse[1])<TIE
                return path,value
            for a,b in reject:
                for i,j in ((a,b),(b,a)):
                    self.adj[i]=[e for e in self.adj[i] if e[0]!=j]
                    del self.cost[i,j]
            self.refresh()


def choose(base,solve):
    if base['uncertain']:
        return 'unknown',None
    if base['exposed']==0:
        return 'same',base
    cap=min(2.,base['high'])
    candidate=solve(cap,False)
    if candidate is None:
        if base['high']<=2.+EPS:
            raise AssertionError('lost a feasible shortest path')
        return 'over',None
    lower=candidate['cost']
    if base['high']<=2.+EPS:
        assert lower<=base['cost']+TIE
        if lower>=base['cost']-TIE:
            return 'same',base
    if candidate['uncertain']:
        candidate=solve(cap,True)
        if candidate is None or candidate['uncertain'] or abs(candidate['cost']-lower)>TIE:
            return 'unknown',None
    assert candidate['high']<=cap+EPS and candidate['length']>=base['length']-TIE
    return 'change',candidate


def run(pair, *, site_field=None):
    from wifinav_v2_routes import legal
    folder,j=pair
    info,g,fid,jobs=inputs(FIRST)
    if site_field is None:
        job,=[t for t in jobs if t['j']==j]
    else:
        job,receiver_field=site_field
        assert job['key']==FIRST and job['j']==j
    finder,y,tol=nav(info,g,fid)
    cfg,z=read(SRC,FIRST)
    p,xyz=z['p'],z['xyz']
    tree=cKDTree(xyz[:,::2])
    origin=tree.data.min(axis=0)
    rc=np.rint((tree.data-origin)/.02).astype(int)[:,::-1]
    mask=np.zeros(rc.max(axis=0)+1,bool)
    mask[tuple(rc.T)]=True
    centers=obstacles(mask,origin)
    db,u,hashes=field(SRC,job,z) if site_field is None else receiver_field
    assert len(db)==len(u)==len(z['xyz'])
    engine=Engine(folder/'segments.so',False)
    @lru_cache(None)
    def valid(a,b):
        return legal(finder,p[a],p[b],y,tol)

    @lru_cache(2)
    def network(worst):
        v=np.where(u,-85. if worst else -75.,db)
        def links():
            for i in range(0,len(z['ij']),8192):
                yield from engine.batch(p,z['ij'][i:i+8192],tree,v)
        return Network(p,links(),valid)

    rows={}
    for n,entry in cfg['paths'].items():
        line=entry['line']
        assert all(valid(a,b) for a,b in zip(line,line[1:]))
        base=evaluate(p,line,tree,db,u)
        assert abs(entry['length']-base['length'])<TIE
        def solve(cap,worst):
            answer=network(worst).solve(line[0],line[-1],cap)
            if not answer:
                return None
            route,cost=answer
            scored=evaluate(p,route,tree,db,u)
            if scored['uncertain']:
                scored['cost']=cost
            else:
                assert abs(scored['cost']-cost)<TIE
            return scored
        try:
            state,alt=choose(base,solve)
        except RuntimeError as exc:
            if 'budget exhausted' not in str(exc):
                raise
            state,alt='unknown',None
        typ=classify(p,centers,base,alt) if state=='change' else dict(kind=state,material=False,obvious=False)
        rows[n]=dict(base=base,alt=alt,**typ)
    counts=Counter(x['kind'] for x in rows.values())
    write(folder/f'ap{j}.json',dict(job=job,blocks=hashes,counts=counts,rows=rows))
    print(j,counts,flush=True)
    return j,digest(folder/f'ap{j}.json')


def main(folder):
    folder.mkdir()
    build(folder/'segments.so',False)
    write(folder/'protocol.json',dict(commit=commit(),spec=SPEC,nav=NAV,radio=FULL,
          source=digest(Path(__file__)),key=FIRST))
    with ProcessPoolExecutor(4) as pool:
        results=dict(pool.map(run,[(folder,j) for j in (0,3,8,4)]))
    write(folder/'manifest.json',dict(protocol=digest(folder/'protocol.json'),files=results))
    print(digest(folder/'manifest.json'))


if __name__=='__main__':
    main(Path(sys.argv[1]))
