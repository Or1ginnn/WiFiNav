"""Apply the frozen trade rule to actual Train tasks, never to rank APs."""
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix

from wifinav_trade import (Network,choose,evaluate,classify,TIE,SRC,FIRST,SPEC,NAV,FULL,
                            inputs,read,nav,obstacles,field,Engine,build,write,commit,digest)
from wifinav_trade_review import summary
from wifinav_dense_paths import shortest


def attach(base,edges,native):
    """Private per-task overlay. No edge belonging to another task is visible."""
    good=np.flatnonzero(np.isfinite(base).all(axis=1))
    tree=cKDTree(base[good])
    line=[native[0]]
    turns=[len(base)]
    for a,b in zip(native,native[1:]):
        n=max(1,int(np.ceil(np.linalg.norm(a-b)/.1)))
        line.extend(np.linspace(a,b,n+1)[1:])
        turns.append(len(base)+len(line)-1)
    points=np.vstack((base,line))
    start=len(base)
    geo=list(range(start,len(points)))
    extra=set(zip(geo,geo[1:]))
    extra.update(zip(turns,turns[1:]))
    for u in geo:
        for v in good[tree.query_ball_point(points[u],.06)]:
            if np.linalg.norm(points[u]-points[v])>1.e-9:
                extra.add((int(v),u))
    return points,np.vstack((edges,sorted(extra))),geo


def run(pair, *, site_field=None):
    from wifinav_v2_routes import legal
    from objectnav_floor_protocol import SingleFloor
    from audit_objectnav_benchmark import physical_check
    folder,j=pair
    info,g,fid,jobs=inputs(FIRST)
    if site_field is None:
        job,=[t for t in jobs if t['j']==j]
    else:
        job,receiver_field=site_field
        assert job['key']==FIRST and job['j']==j
    finder,y,tol=nav(info,g,fid)
    rule=SingleFloor(finder,y,tol,.2,500)
    _,z=read(SRC,FIRST)
    tree=cKDTree(z['xyz'][:,::2])
    origin=tree.data.min(axis=0)
    rc=np.rint((tree.data-origin)/.02).astype(int)[:,::-1]
    mask=np.zeros(rc.max(axis=0)+1,bool)
    mask[tuple(rc.T)]=True
    centers=obstacles(mask,origin)
    db,u,hashes=field(SRC,job,z) if site_field is None else receiver_field
    assert len(db)==len(u)==len(z['xyz'])
    engine=Engine(folder/'segments.so',False)

    @lru_cache(2)
    def shared(worst):
        v=np.where(u,-85. if worst else -75.,db)
        return [(a,b,parts) for i in range(0,len(z['ij']),8192)
                for a,b,parts in engine.batch(z['p'],z['ij'][i:i+8192],tree,v)]

    def task(t):
        native=np.array(t['native'])
        physical_check(finder,native.tolist(),y,tol)
        assert rule.is_stop(native[-1],np.array(t['verified_viewpoints_xyz']))
        p,e,geo=attach(z['p'],z['ij'],native)
        s,h=geo[0],geo[-1]
        assert np.array_equal(p[[s,h]],native[[0,-1]])
        @lru_cache(None)
        def valid(a,b):
            return legal(finder,p[a],p[b],y,tol)
        d=np.linalg.norm(p[e[:,0]]-p[e[:,1]],axis=1)
        matrix=csr_matrix((d,tuple(e.T)),shape=(len(p),)*2)
        line=shortest(matrix+matrix.T,s,h,valid)
        base=evaluate(p,line,tree,db,u)
        native_length=float(np.linalg.norm(np.diff(native,axis=0),axis=1).sum())
        native_ok=all(legal(finder,a,b,y,tol) for a,b in zip(native,native[1:]))
        if native_ok:
            assert base['length']<=native_length+TIE
        def solve(cap,worst):
            from itertools import chain
            v=np.where(u,-85. if worst else -75.,db)
            extra=engine.batch(p,e[len(z['ij']):],tree,v)
            net=Network(p,chain(shared(worst),extra),valid)
            answer=net.solve(s,h,cap)
            if answer is None:
                return None
            route,cost=answer
            val=evaluate(p,route,tree,db,u)
            if val['uncertain']:
                val['cost']=cost
            else:
                assert abs(cost-val['cost'])<TIE
            return val
        try:
            state,alt=choose(base,solve)
        except RuntimeError as exc:
            if 'budget exhausted' not in str(exc):
                raise
            state,alt='unknown',None
        for v in [base,alt]:
            if v is not None:
                physical_check(finder,p[v['line']].tolist(),y,tol)
        typ=classify(p,centers,base,alt) if state=='change' else dict(kind=state,material=False,obvious=False)
        return dict(base=base,alt=alt,**typ,native_ok=native_ok,native_length=native_length,
                    category=t['category'],spl_reference_m=t['spl_reference_m'],
                    local=p[len(z['p']):].tolist())

    rows={}
    for t in g['tasks']:
        if t['floor']==fid:
            rows[t['source_row']]=task(t)
            print(j,len(rows),rows[t['source_row']]['kind'],flush=True)
    assert len(rows)==34 and set(rows)=={r['row'] for r in info['rows']}
    stats=summary(list(rows.values()))
    write(folder/f'ap{j}.json',dict(job=job,blocks=hashes,stats=stats,rows=rows))
    print(j,stats,flush=True)
    return j,digest(folder/f'ap{j}.json')


def main(folder):
    folder.mkdir()
    build(folder/'segments.so',False)
    write(folder/'protocol.json',dict(commit=commit(),spec=SPEC,nav=NAV,radio=FULL,
          source=digest(Path(__file__)),key=FIRST,native_step=.1,connect=.06,site=0))
    with ProcessPoolExecutor(4) as pool:
        results=dict(pool.map(run,[(folder,j) for j in (0,3,8,4)]))
    write(folder/'manifest.json',dict(protocol=digest(folder/'protocol.json'),files=results))
    print(digest(folder/'manifest.json'))


if __name__=='__main__':
    main(Path(sys.argv[1]))
