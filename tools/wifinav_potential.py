"""Train geometry audit. No radio labels, no frontier or policy outcomes."""
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from wifinav_dense_examples import files, read, NAV
from wifinav_trade import SRC,inputs,nav,obstacles,enclosed,offset
from wifinav_trade_tasks import attach
from wifinav_detour import trace,sample
from wifinav_grid2 import commit,digest,write,load

BINS=(1.25,1.5,2.0)


def signatures(p,edges,centers):
    """Bit i is crossing parity against the horizontal ray of island i."""
    if len(centers)>30:
        raise ValueError('too many islands')
    flags=np.zeros(len(edges),np.int32)
    x,y=p[edges[:,0]].T
    u,v=p[edges[:,1]].T
    for i,(cx,cy) in enumerate(centers):
        ix=np.flatnonzero((y>cy)!=(v>cy))
        cross=x[ix]+(cy-y[ix])*(u[ix]-x[ix])/(v[ix]-y[ix])>cx
        flags[ix[cross]]|=1<<i
    return flags


def tree_flags(p,pred,centers):
    parent=pred.copy()
    bad=parent<0
    parent[bad]=np.flatnonzero(bad)
    f=signatures(p,np.column_stack((parent,np.arange(len(p)))),centers)
    while True:
        higher=parent[parent]
        if np.array_equal(higher,parent):
            return f
        f^=f[parent]
        parent=higher


def bridges(p,edges,w,centers,ds,parents,ref):
    """Minimum length of a walk differing from reference on at least one island.

    Join shortest prefixes/suffixes with one edge. If none of the joins along
    a given walk has different parity (including zero-length vertex joins),
    then each transition agrees with the prefix labels, so that walk has
    reference parity too. Joins may repeat nodes. This is an optimistic
    lower bound on the length of a legal, separated, simple alternate.
    """
    if not len(centers):
        return []
    fs,ft=[tree_flags(p,r,centers) for r in parents]
    bits=signatures(p,edges,centers)
    out=[]
    for a,b,flag,cost in [(edges[:,0],edges[:,1],bits,w),(edges[:,1],edges[:,0],bits,w),
                           (np.arange(len(p)),np.arange(len(p)),0,0.)]:
        diff=fs[a]^ft[b]^flag^ref
        dist=ds[0,a]+cost+ds[1,b]
        ix=np.flatnonzero((diff!=0)&np.isfinite(dist))
        if not len(ix):
            continue
        for val in np.unique(diff[ix]):
            sub=ix[diff[ix]==val]
            j=sub[np.argmin(dist[sub])]
            out.append((float(dist[j]),int(a[j]),int(b[j]),int(val)))
    return sorted(out)


def simple(points):
    """Reject repeated positions, geometric crossings and tight out-and-backs."""
    if len(np.unique(np.round(points,6),axis=0))!=len(points):
        return False
    t=np.r_[0,np.cumsum(np.linalg.norm(np.diff(points,axis=0),axis=1))]
    if t[-1]<=0:
        return False
    x,d=sample(points)
    a=x[::5]
    pairs=cKDTree(a).query_pairs(.16,output_type='ndarray')
    if len(pairs) and np.any(np.abs(np.diff(d[::5][pairs],axis=1))>=1.):
        return False
    # Exact segment test. Original native chords can span multiple metres.
    a,b=points[:-1],points[1:]
    lo,hi=np.minimum(a,b),np.maximum(a,b)
    i,j=np.triu_indices(len(a),2)
    keep=np.all((hi[i]>=lo[j])&(hi[j]>=lo[i]),axis=1)
    i,j=i[keep],j[keep]
    def side(u,v):
        dx,dy=(b[u]-a[u]).T
        x,y=(v-a[u]).T
        return dx*y-dy*x
    return not np.any((side(i,a[j])*side(i,b[j])<=0)&(side(j,a[i])*side(j,b[i])<=0))


def waypoints(p,ds,pred,near):
    """Additional witness search, not used to prove absence."""
    total=ds.sum(axis=0)
    ids=np.flatnonzero(np.isfinite(total)&(pred[0]!=pred[1]))
    if not len(ids):
        return []
    tree=cKDTree(sample(near)[0])
    gap=tree.query(p[ids],distance_upper_bound=2.1)[0]
    choices=[]
    for width in (.72,1.05,1.55,2.0):
        ix=ids[gap>=width]
        if not len(ix):
            continue
        # Different longitudinal slices and sides of long straight halls.
        key=tree.query(p[ix])[1]
        band=np.minimum(4,key*5//len(tree.data))
        for n in range(5):
            sub=ix[band==n]
            if len(sub):
                v=sub[np.argmin(total[sub])]
                choices.append((float(total[v]),int(v),int(v),0))
    return choices


def traversable(finder,p,edges):
    # Same bidirectional no-sliding check as legal(). Surface and geodesic
    # checks still run for every segment of each reported witness.
    ok=np.ones(len(edges),bool)
    for i in range(0,len(edges),16384):
        e=edges[i:i+16384]
        for x,y in ((0,1),(1,0)):
            a,b=p[e[:,x]],p[e[:,y]]
            ends=np.array([finder.try_step_no_sliding(u,v) for u,v in zip(a,b)])
            ok[i:i+len(e)]&=np.isfinite(ends).all(axis=1)&(np.hypot(ends[:,0]-b[:,0],ends[:,2]-b[:,2])<=.01)
    return edges[ok]


def audit_one(t,old,z,centers,finder,y,tol,shared):
    from wifinav_v2_routes import legal
    from audit_objectnav_benchmark import physical_check
    native=np.asarray(t['native'])
    physical_check(finder,native.tolist(),y,tol)
    near=native[:,::2]
    length=float(np.linalg.norm(np.diff(native,axis=0),axis=1).sum())
    pts,e,geo=attach(z['p'],z['ij'],native)
    s,h=geo[0],geo[-1]
    e=np.vstack((z['ij'],traversable(finder,pts,e[len(z['ij']):])))
    assert np.array_equal(pts[[s,h]],native[[0,-1]])
    w=np.linalg.norm(pts[e[:,0]]-pts[e[:,1]],axis=1)
    assert (w>0).all()
    mat=csr_matrix((w,tuple(e.T)),shape=(len(pts),)*2)
    mat=mat+mat.T
    ds,pred=dijkstra(mat,indices=[s,h],return_predecessors=True)
    if np.isfinite(ds[0,h]):
        assert abs(ds[0,h]-ds[1,s])<1.e-7
    p=pts[:,::2]
    ref=int(np.bitwise_xor.reduce(signatures(near,np.column_stack((np.arange(len(near)-1),np.arange(1,len(near)))),centers)))
    joins=bridges(p,e,w,centers,ds,pred,ref)
    label='single' if len(old)==1 else 'island' if any(q['islands'] for q in old[1:]) else 'other'
    result=dict(row=t['source_row'],cat=t['category'],old=label,length=length,
                start=near[0].tolist(),stop=near[-1].tolist(),near=near.tolist(),
                bound=joins[0][0] if joins else None,wide=None,channel=None,shield=None,
                connected=bool(np.isfinite(ds[0,h])),mutual=None)
    if not result['connected']:
        return result
    @lru_cache(None)
    def valid(a,b):
        if max(a,b)<len(z['p']):
            return shared(min(a,b),max(a,b))
        return legal(finder,pts[a],pts[b],y,tol)
    seen=set()
    for dist,a,b,flag in sorted(joins+waypoints(p,ds,pred,near)):
        if dist<=length+1.e-7:
            continue
        if result['wide'] and not flag and (not joins or result['shield']):
            continue
        if result['channel'] and result['shield']:
            break
        left,right=trace(pred[0],s,a),trace(pred[1],h,b)
        path=left+right[::-1][int(a==b):]
        if len(set(path))!=len(path) or tuple(path) in seen:
            continue
        seen.add(tuple(path))
        q=p[path]
        islands=enclosed(near,q,centers)
        if flag:
            assert sum(1<<i for i in islands)==flag
        if not islands and result['wide']:
            continue
        run,_=offset(near,q)
        if run<1.:
            continue
        reverse,_=offset(q,near)
        if not simple(q):
            continue
        if not all(valid(i,j) for i,j in zip(path,path[1:])):
            continue
        assert abs(dist-np.linalg.norm(np.diff(pts[path],axis=0),axis=1).sum())<1.e-7
        record=dict(length=dist,span=run,reverse=reverse,islands=islands,points=q.tolist())
        if result['wide'] is None:
            result['wide']=record
        if islands:
            assert result['bound'] is not None and dist>=result['bound']-1.e-7
            if result['channel'] is None:
                result['channel']=record
            if reverse>=1. and result['mutual'] is None:
                result['mutual']=record
            if reverse>2.05 and result['shield'] is None:
                result['shield']=record
    return result


def floor(args):
    from wifinav_v2_routes import legal
    out,key,batch=args
    info,g,fid,_=inputs(key)
    finder,y,tol=nav(info,g,fid)
    _,z=read(SRC,key)
    keep=out/(key+'.npz')
    with np.load(keep) as clean:
        z['ij']=clean['edges']
    ground=z['xyz'][:,::2]
    origin=ground.min(axis=0)
    ix=np.rint((ground-origin)/.02).astype(int)
    mask=np.zeros(ix.max(axis=0)[::-1]+1,bool)
    mask[ix[:,1],ix[:,0]]=True
    centers=obstacles(mask,origin)
    src={t['source_row']:t for t in g['tasks'] if t['floor']==fid}
    @lru_cache(None)
    def shared(a,b):
        return legal(finder,z['p'][a],z['p'][b],y,tol)
    rows=[]
    for item in info['rows'][batch::4]:
        rows.append(audit_one(src[item['row']],item['lines'],z,centers,finder,y,tol,shared))
    path=out/f'{key}-{batch}.json'
    write(path,dict(key=key,centers=centers.tolist(),rows=rows))
    print(key,batch,len(rows),sum(bool(r['channel']) for r in rows),flush=True)
    return path.name,digest(path)


def summarize(rows):
    def below(r,k,v):
        return r[k] is not None and r[k]['length']<=v*r['length']+1.e-7
    return dict(n=len(rows),old=sum(r['old']=='island' for r in rows),
                wide=sum(bool(r['wide']) for r in rows),channel=sum(bool(r['channel']) for r in rows),
                shield=sum(bool(r['shield']) for r in rows),
                potential=sum(r['bound'] is not None for r in rows),
                strict_cap=sum(r['bound'] is not None and r['length']>2.05 for r in rows),
                bins={str(b):dict(upper=sum(r['bound'] is not None and r['bound']<=b*r['length']+1.e-7 for r in rows),
                      found=sum(below(r,'channel',b) for r in rows)) for b in BINS})


def prepare(args):
    out,key=args
    info,g,fid,_=inputs(key)
    finder,_,_=nav(info,g,fid)
    _,z=read(SRC,key)
    good=traversable(finder,z['p'],z['ij'])
    path=out/(key+'.npz')
    np.savez(path,edges=good)
    print(key,'kept',len(good),len(z['ij']),flush=True)
    return key,dict(sha=digest(path),all=len(z['ij']),kept=len(good))


def run(out):
    out.mkdir()
    keys=list(files(SRC))
    assert len(keys)==10
    setup=dict(commit=commit(),nav=NAV,step=.02,keys=keys,bins=BINS,code=digest(Path(__file__)))
    write(out/'plan.json',setup)
    with ProcessPoolExecutor(12) as pool:
        clean=dict(pool.map(prepare,[(out,k) for k in reversed(keys)]))
        hashes=dict(pool.map(floor,[(out,k,b) for k in reversed(keys) for b in range(4)]))
    rows=[]
    for name,h in hashes.items():
        block=load(out/name)
        assert digest(out/name)==h
        rows.extend([dict(key=block['key'],**r) for r in block['rows']])
    assert len(rows)==len({(r['key'],r['row']) for r in rows})==488
    assert sum(r['old']=='island' for r in rows)==94
    stats=summarize(rows)
    write(out/'summary.json',dict(stats=stats,plan=digest(out/'plan.json'),files=hashes,clean=clean))
    print(stats,digest(out/'summary.json'))


if __name__=='__main__':
    run(Path(sys.argv[1]))
