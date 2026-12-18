"""Can the unresolved fixed-AP cases possibly supply the missing separated solutions?"""
from pathlib import Path
import sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.sparse.csgraph import dijkstra, connected_components
from scipy.spatial import cKDTree
from wifinav_position import (sources,scene,BASE,checked,load,write,digest,commit,
    Engine,attach,traversable,weights,matrix,TIE)
from wifinav_detour import sample,trace
from wifinav_link import evidence,simple
from wifinav_v2_routes import legal

SITES='b964fcd884ce82a8ccc528c93ec3f5a0a055097ac55d47d8dd3ca032eaa86fa1'


def span_bound(p,e,w,s,t,near,upper):
    """Any optimum costing <= upper uses only edges compatible with both relaxed distances.
    Bound the length of every contiguous interval outside the half-metre tube."""
    ds,dt=dijkstra(matrix(e,w,len(p)),indices=[s,t])
    a,b=e.T
    viable=np.minimum(ds[a]+dt[b],ds[b]+dt[a])+w<=upper+2*TIE
    if not viable.any():
        raise ValueError('witness outside relaxation')
    a,b=e[viable].T
    tree=cKDTree(sample(np.array(near))[0])
    d=np.linalg.norm(p[a]-p[b],axis=1)
    # Endpoint-to-sampled-polyline distance overestimates actual distance.
    # Distance to a set is 1-Lipschitz. Long chords are sampled more densely.
    far=np.maximum(tree.query(p[a,::2])[0],tree.query(p[b,::2])[0])+d*.5>=.5-1e-6
    for i in np.flatnonzero(far&(d>.12)):
        samples=sample(p[[a[i],b[i]],::2])[0]
        far[i]=tree.query(samples)[0].max()+.005>=.5-1e-6
    if not far.any():
        return 0.
    u,v=a[far],b[far]
    from scipy.sparse import csr_matrix
    adjacency=csr_matrix((d[far],(u,v)),shape=(len(p),)*2)
    _,c=connected_components(adjacency,directed=False)
    ids=np.unique(np.r_[u,v])
    _,ix=np.unique(c[ids],return_inverse=True)
    lo=np.full(ix.max()+1,np.inf)
    end=lo.copy()
    np.minimum.at(lo,ix,ds[ids])
    np.minimum.at(end,ix,dt[ids])
    return float(np.max(upper+2*TIE-lo-end))


def check(args):
    folder,k,rec,info,h=args
    from functools import lru_cache
    src=folder/'base01'
    record=load(checked(src/(k+'.json'),h))
    pending={i:v for i,v in record['rows'].items() if v['kind']=='unknown'}
    if not pending:
        return {}
    g,f,mesh=scene(info)
    assert mesh==record['mesh']
    fid=k.split('.')[1]
    y,tol=g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    with np.load(checked(src/(k+'.npz'),record['graph'])) as data:
        p,e=data['p'],data['edges']
    with np.load(checked(BASE/'fields'/(k+'.npz'),rec['sha'])) as z:
        tree=cKDTree(z['xyz'][:,::2])
        db,u=z['clean'],z['uncertain']
    eng=Engine(src/'segments.so',False)
    @lru_cache(None)
    def shared(high):
        v=np.where(u,-85. if high else -75.,db)
        return v,weights(eng,p,e,tree,v)
    answers={}
    for task in g['tasks']:
        i=str(task['source_row'])
        if task['floor']!=fid or i not in pending:
            continue
        a=pending[i]['base']
        pt,edges,line=attach(p,e,np.asarray(task['native']))
        extra=traversable(f,pt,edges[len(e):])
        edges=np.vstack((e,extra))
        s,t=line[0],line[-1]
        options=[]
        for worst in (False,True):
            v,w=shared(worst)
            cost=np.r_[w,weights(eng,pt,extra,tree,v)]
            if not worst:
                low=cost
            _,pred=dijkstra(matrix(edges,cost,len(pt)),indices=t,return_predecessors=True)
            path=trace(pred,t,s)[::-1]
            if path and simple(pt[path,::2]) and all(legal(f,pt[j],pt[l],y,tol) for j,l in zip(path,path[1:])):
                proof=evidence(pt,path,tree,np.where(u,-85.,db),u)
                if proof['high']<=min(a['low'],2)+1e-9:
                    options.append(dict(cost=proof['cost'],line=path,peak=proof['high']))
        if a['high']<=2+1e-9:
            # Near is feasible for its own realized cap, even when the cap itself varies.
            options.append(dict(cost=a['cost']+2*a['length'] if a['uncertain'] else a['cost'],line='near'))
        best=min(options,key=lambda x:x['cost']) if options else None
        span=span_bound(pt,edges,low,s,t,a['points'],best['cost']) if best else None
        answers[i]=dict(witness=best,span=span,excluded=span is not None and span<1.-1e-6)
    assert answers.keys()==pending.keys()
    return answers


def main(folder,out):
    grid,fields=sources()
    src=folder/'base01/manifest.json'
    meta=load(src)
    assert not meta['errors'] and meta['files'].keys()==grid.keys()
    records=load(checked(folder/'sites01/sites.json',SITES))['floors']
    keys=[k for k in records if records[k]['status']!='compare']
    with ProcessPoolExecutor(18) as pool:
        result=dict(zip(keys,pool.map(check,[(folder,k,fields[k],grid[k],meta['files'][k]) for k in keys])))
    problems=[r for sub in result.values() for r in sub.values()]
    n=sum(r['excluded'] for r in problems)
    assert not out.exists()
    write(out,dict(source=digest(src),sites=SITES,commit=commit(),code=digest(Path(__file__)),
          count=len(problems),excluded=n,floors=result))
    print(len(problems),n,digest(out))


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
