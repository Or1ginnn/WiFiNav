"""Lazy optimistic shortest path. Unmeasured cells can bound cost but never certify service."""
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ProcessPoolExecutor
import sys
import os
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from wifinav_dense_examples import read
from wifinav_dense_check import EXAMPLES,Routes,measure,block
from wifinav_recovery import extend,search
from types import SimpleNamespace
from wifinav_dense_radio import inputs
from wifinav_dense_paths import nav
from wifinav_grid2 import archive,checked,commit,compute,digest,load,validate,write
from wifinav_spatial import pieces
from wifinav_batch2 import grouping

# Computational limit only. Never certify a route above this bound.
SLACK=.012


def subgraph(z,s,t,d):
    # A path costing <= d+slack cannot contain a vertex outside this set.
    # Costs on the relaxed graph are lower bounds even before checking legality.
    p=z['p']
    a,b=z['ij'].T
    m=csr_matrix((np.linalg.norm(p[a]-p[b],axis=1),(a,b)),shape=(len(p),len(p)))
    lo,hi=dijkstra(m+m.T,indices=[s,t])
    assert abs(lo[t]-d)<1.e-7
    selected=(lo+hi<=d+SLACK+1.e-8)
    ids=np.flatnonzero(selected)
    remap=np.full(len(p),-1)
    remap[ids]=np.arange(len(ids))
    return ids,remap,z['ij'][selected[a]&selected[b]]


def evidence(root,i,extra=None):
    row=load(root/'check/examples.json')['results'][i]
    job=row['job']
    cfg,z=read(root,job['key'])
    record=load(checked(root/'examples/plan.json',EXAMPLES))['jobs'][i]
    v,m,h=block(root/'examples'/str(i),EXAMPLES,dict(record=record))
    assert h==row['sha'] and record['job']==job and int(row['pair'])==record['pair']
    db=np.full(len(z['p']),np.nan)
    mask=np.ones(len(db),bool)
    ix=cfg['paths'][row['pair']]['rx']
    db[ix],mask[ix]=v,m
    for folder in extra or []:
        plan=folder/'plan.json'
        req=load(plan)['jobs'][str(i)]
        if req.get('rx'):
            v,m,h=block(folder/str(i),digest(plan),dict(i=i))
            assert np.isnan(db[req['rx']]).all()
            db[req['rx']],mask[req['rx']]=v,m
    return row,z,db,mask


def bounded_search(sub,engine,s,t,limit):
    # Only discard directed edges proven too long even with perfect coverage.
    # This also prevents large numbers of short backwards steps in a tight tie.
    p=sub['p']
    u,v=sub['ij'].T
    dist=np.linalg.norm(p[u]-p[v],axis=1)
    mat=csr_matrix((dist,(u,v)),shape=(len(p),len(p)))
    left,right=dijkstra(mat+mat.T,indices=[s,t])
    use=np.minimum(left[u]+right[v],left[v]+right[u])+dist<=limit+1.e-8
    adj=[[] for _ in p]
    extend(adj,p,SimpleNamespace(tree=engine.tree,db=engine.db),
           list(map(tuple,sub['ij'][use].tolist())),set(),.05)
    fwd=[[(j,d,r,h) for j,d,r,h in row if left[i]+d+right[j]<=limit+1.e-8]
         for i,row in enumerate(adj)]
    rev=[[(j,d,r,h) for j,d,r,h in row if right[i]+d+left[j]<=limit+1.e-8]
         for i,row in enumerate(adj)]
    while True:
        best=search(fwd,s,t,2.,p)
        if best is None or best[1]>limit:
            return None
        line,cost=best
        bad=[(a,b) for a,b in zip(line,line[1:]) if not engine.valid(a,b)]
        if not bad:
            break
        for a,b in bad:
            for x,y in [(a,b),(b,a)]:
                for graph in [fwd,rev]:
                    graph[x]=[e for e in graph[x] if e[0]!=y]
    back=search(rev,t,s,2.,p)
    assert back and abs(back[1]-cost)<1.e-7
    ans=measure(p,line,engine.tree,engine.db,engine.u)
    assert abs(ans['length']-cost)<1.e-7 and ans['high']<=2+1.e-9
    return ans


def propose(args):
    from wifinav_v2_routes import legal
    root,i,extra=args
    row,z,db,mask=evidence(root,i,extra)
    assert row['state']=='pending'
    key=row['job']['key']
    info,g,fid,_=inputs(key)
    finder,y,tol=nav(info,g,fid)
    base=row['base']
    s,t=base['line'][0],base['line'][-1]
    ids,remap,e=subgraph(z,s,t,base['length'])
    sub=dict(xyz=z['xyz'],p=z['p'][ids],ij=remap[e])
    # Unmeasured/uncertain is treated as good strictly for a lower bound.
    optimistic=np.where(mask,-75.,db)
    def valid(a,b):
        return legal(finder,sub['p'][a],sub['p'][b],y,tol)
    engine=Routes(sub,optimistic,np.zeros_like(mask),valid)
    try:
        route=bounded_search(sub,engine,int(remap[s]),int(remap[t]),base['length']+SLACK)
    except RuntimeError as err:
        if str(err)!='recovery state budget exhausted, no certificate':
            raise
        return i,dict(status='budget')
    if route is None or route['length']>base['length']+SLACK:
        return i,dict(status='outside')
    path=ids[route['line']].tolist()
    assert path[0]==s and path[-1]==t and route['length']>=base['length']-1.e-7
    ix=np.unique(pieces(z['p'][path],engine.tree)[1])
    rx=ix[np.isnan(db[ix])].tolist()
    print(i,len(ids),len(rx),route['length']-base['length'],flush=True)
    return i,dict(status='test',lower=route['length'],line=path,rx=rx,job=row['job'])


def prepare(root,out,extra):
    out.mkdir()
    base=load(root/'check/examples.json')['results']
    ids=[i for i,row in enumerate(base) if row['state']=='pending']
    if extra:
        prior=load(extra[-1]/'summary.json')
        ids=[i for i in ids if str(i) in prior['cases'] and prior['cases'][str(i)]['state'] in ('fail','budget')]
    with ProcessPoolExecutor(6) as pool:
        jobs=dict(pool.map(propose,[(root,i,extra) for i in ids]))
    write(out/'plan.json',dict(commit=commit(),code=digest(Path(__file__)),slack=SLACK,jobs=jobs,
         examples=digest(root/'check/examples.json'),extra=[digest(t/'summary.json') for t in extra]))
    print(digest(out/'plan.json'),sum(len(t.get('rx',[])) for t in jobs.values()))


def simulate(root,out):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    plan=load(out/'plan.json')
    assert digest(Path(__file__))==plan['code']
    with TemporaryDirectory(dir=out) as tmp,grouping('pair'):
        current=None
        for i,q in plan['jobs'].items():
            if not q.get('rx'):
                continue
            folder=out/i
            try:
                folder.mkdir()
            except FileExistsError:
                continue
            job=q['job']
            key=job['key']
            if current!=key:
                if current is not None:
                    del world,structure
                cfg,z=read(root,key)
                _,g,fid,jobs=inputs(key)
                world,structure=make_scene(g,Path(tmp))
                current=key
            assert job in jobs
            g['floors'][fid]['candidates']=[job['site']]
            arrays,stats=compute(world,g,fid,z['xyz'][q['rx']])
            counts=validate(arrays,len(q['rx']))
            sha=archive(folder/'rx.npz',**arrays)
            write(folder/'done.json',dict(plan=digest(out/'plan.json'),sha=sha,i=int(i),
                  counts=counts,gpu=os.environ['CUDA_VISIBLE_DEVICES'],stats=stats))
            print(i,counts,flush=True)


def check(root,out,extra):
    plan=load(out/'plan.json')
    assert plan['examples']==digest(root/'check/examples.json')
    assert plan['extra']==[digest(f/'summary.json') for f in extra]
    cases={}
    for i,q in plan['jobs'].items():
        if q['status']!='test':
            cases[i]=dict(state=q['status'])
            continue
        row,z,db,mask=evidence(root,int(i),extra+[out])
        assert row['job']==q['job']
        result=measure(z['p'],q['line'],cKDTree(z['xyz'][:,::2]),db,mask)
        assert abs(result['length']-q['lower'])<1.e-7
        assert result['length']<=row['base']['length']+SLACK+1.e-8
        cases[i]=dict(state=result['verdict'],route=result,sha=digest(out/i/'done.json') if q['rx'] else None)
        print(i,result['verdict'],result['high'],result['length']-row['base']['length'])
    assert not (out/'summary.json').exists()
    write(out/'summary.json',dict(plan=digest(out/'plan.json'),cases=cases))


if __name__=='__main__':
    cmd,root,tag,*prior=sys.argv[1:]
    root=Path(root)
    if cmd=='simulate':
        simulate(root,root/tag)
    else:
        {'prepare':prepare,'check':check}[cmd](root,root/tag,[root/f for f in prior])
