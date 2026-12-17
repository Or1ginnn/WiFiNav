"""Review map probes only. Never promote a blocked alternative to a reference."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import sys


import numpy as np
from scipy.spatial import cKDTree

from wifinav_dense_radio import FIRST,inputs
from wifinav_dense_paths import nav
from wifinav_dense_examples import files,read,NAV
from wifinav_grid2 import checked,commit,digest,load,ranges,validate,write
from wifinav_recovery import EPS,extend,score,search
from wifinav_retest_verify import longest
from wifinav_spatial import pieces

FULL='a85f17c4bda796f96b551e2559afde8325c1d455104284a9c91f902f33660206'
EXAMPLES='98383541da9815cec6afb84aa99e8196256ce8ac1f9e9c3bd7dcb1e65db89574'


def block(folder,pin,record):
    meta=load(folder/'done.json')
    assert meta['plan']==pin and all(meta[k]==v for k,v in record.items())
    with np.load(checked(folder/'rx.npz',meta['sha'])) as data:
        assert validate(data,meta['counts']['n'])==meta['counts']
        return data['clean'],data['uncertain'],digest(folder/'done.json')


def field(root,job,z):
    cfg=load(checked(root/'full/plan.json',FULL))
    assert job in cfg['jobs']
    assert np.array_equal(np.load(checked(root/'full/grid.npz',cfg['grid']))['xyz'],z['xyz'])
    rows=[]
    for a,b in ranges(cfg['n']):
        folder=root/'full'/f"ap{job['j']:02}_{a:06}"
        row=block(folder,FULL,dict(job=job,start=a,end=b))
        assert len(row[0])==b-a
        rows.append(row)
    db,u,h=zip(*rows)
    return np.concatenate(db),np.concatenate(u),h


def measure(p,line,tree,db,u):
    assert len(set(line))==len(line) and len(set(map(tuple,p[line])))==len(line)
    parts=pieces(p[line],tree)
    a,ix,d=parts
    s=score(parts,db,u)
    weak=db[ix]<-75
    for mask,k in [(weak,'peak'),(weak|u[ix],'high'),(weak&~u[ix],'low')]:
        assert abs(longest(a,d,mask)-s[k])<1.e-7
        assert abs(longest(a[::-1],d[::-1],mask[::-1])-s[k])<1.e-7
    s.update(line=line,min_db=float(db[ix].min()),uncertain=int(len(np.unique(ix[u[ix]]))))
    return s


def decide(base,solve):
    if base['high']<=2+EPS:
        return 'same',base,None
    if base['low']<=2+EPS:
        return 'uncertain',None,None
    optimistic=solve(False)
    if optimistic is None:
        return 'infeasible',None,None
    assert optimistic['length']+1.e-7>=base['length']
    if optimistic['high']<=2+EPS:
        return 'change',optimistic,None
    conservative=solve(True)
    if conservative is not None:
        assert conservative['high']<=2+EPS
        if abs(conservative['length']-optimistic['length'])<1.e-7:
            return 'change',conservative,None
    return 'uncertain',None,conservative


class Routes:
    def __init__(self,z,db,u,valid):
        self.z,self.p,self.db,self.u=z,z['p'],db,u
        self.tree=cKDTree(z['xyz'][:,::2])
        self.valid=valid
        self.graphs={}
        self.invalid=set()

    def solve(self,s,t,pessimistic):
        if pessimistic not in self.graphs:
            adj=[[] for _ in self.p]
            v=np.where(self.u,(-76. if pessimistic else -75.),self.db)
            extend(adj,self.p,SimpleNamespace(db=v,tree=self.tree),
                   list(map(tuple,self.z['ij'].tolist())),self.invalid,.05)
            self.graphs[pessimistic]=adj
        adj=self.graphs[pessimistic]
        while True:
            fwd=search(adj,s,t,2.,self.p)
            if fwd is None:
                assert search(adj,t,s,2.,self.p) is None
                return None
            line,cost=fwd
            bad=[tuple(sorted((i,j))) for i,j in zip(line,line[1:]) if not self.valid(i,j)]
            if not bad:
                break
            self.invalid.update(bad)
            for graph in self.graphs.values():
                for i,j in bad:
                    graph[i]=[e for e in graph[i] if e[0]!=j]
                    graph[j]=[e for e in graph[j] if e[0]!=i]
        rev=search(adj,t,s,2.,self.p)
        assert rev is not None and abs(rev[1]-cost)<1.e-7
        result=measure(self.p,line,self.tree,self.db,self.u)
        assert abs(result['length']-cost)<1.e-7 and result['low']<=2+EPS
        return result


def process(root,j,out):
    from functools import lru_cache
    from wifinav_v2_routes import legal
    info,g,fid,jobs=inputs(FIRST)
    finder,y,tol=nav(info,g,fid)
    cfg,z=read(root,FIRST)
    job,=[t for t in jobs if t['j']==j]
    db,u,hashes=field(root,job,z)
    @lru_cache(None)
    def valid(i,k):
        return legal(finder,z['p'][i],z['p'][k],y,tol)
    routes=Routes(z,db,u,valid)
    results={}
    for n,item in cfg['paths'].items():
        line=item['line']
        assert all(valid(a,b) for a,b in zip(line,line[1:]))
        base=measure(z['p'],line,routes.tree,db,u)
        assert abs(base['length']-item['length'])<1.e-7
        if base['low']>2+EPS:
            print('search',j,n,base['low'],flush=True)
        try:
            state,blue,witness=decide(base,lambda mode:routes.solve(line[0],line[-1],mode))
        except RuntimeError as e:
            if str(e)!='recovery state budget exhausted, no certificate':
                raise
            state,blue,witness='budget',None,None
        if blue:
            assert [blue['line'][0],blue['line'][-1]]==[line[0],line[-1]]
            assert blue['high']<=2+EPS
        results[n]=dict(base=base,state=state,blue=blue,witness=witness)
        if n=='1':
            print('first',j,base['length'],base['high'],base['min_db'],state,flush=True)
    counts=Counter(r['state'] for r in results.values())
    print(j,counts,flush=True)
    assert not out.exists()
    write(out,dict(nav=NAV,plan=FULL,job=job,inputs=hashes,code=digest(Path(__file__)),
          commit=commit(),counts=counts,results=results,invalid=sorted(routes.invalid)))


def examples(root,out):
    plan=load(checked(root/'examples/plan.json',EXAMPLES))
    assert plan['nav']==NAV
    results=[]
    for i,rec in enumerate(plan['jobs']):
        job,n=rec['job'],str(rec['pair'])
        key=job['key']
        cfg,z=read(root,key)
        v,m,h=block(root/'examples'/str(i),EXAMPLES,dict(record=rec))
        item=cfg['paths'][n]
        assert job in cfg['jobs'] and cfg['review'][str(job['j'])]==int(n)
        db,u=np.full(len(z['p']),np.nan),np.ones(len(z['p']),bool)
        db[item['rx']],u[item['rx']]=v,m
        base=measure(z['p'],item['line'],cKDTree(z['xyz'][:,::2]),db,u)
        assert abs(base['length']-item['length'])<1.e-7
        state={'pass':'same','fail':'pending','unknown':'uncertain'}[base['verdict']]
        results.append(dict(job=job,pair=n,sha=h,base=base,state=state,blue=base if state=='same' else None))
    assert not out.exists()
    write(out,dict(nav=NAV,plan=EXAMPLES,commit=commit(),code=digest(Path(__file__)),results=results))
    print(Counter(x['state'] for x in results))


if __name__=='__main__':
    root,mode,out=sys.argv[1:]
    if mode=='examples':
        examples(Path(root),Path(out))
    else:
        process(Path(root),int(mode),Path(out))
