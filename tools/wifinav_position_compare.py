"""Map-only nomination on full 10 cm fields, never ground truth for a 2 cm reference."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import numpy as np
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from wifinav_detour import graph, obstacles, pairs, trace, BASE
from wifinav_grid2 import checked, digest, load, write, commit, ROOT
from wifinav_trade import classify, TIE
from wifinav_trade_sites import stats,select
from wifinav_retest_radio import read
from wifinav_recovery import peak


def geometry(root,k,split):
    import habitat_sim
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_v2_routes import legal
    info,z=read(root/'geo',k)
    g=load(checked(ROOT/info['geometry'],info['sha']))
    assert g['split']==split
    y,tol=g['floors'][k.split('.')[1]]['y'],g['config']['floor_tolerance_m']
    f=habitat_sim.PathFinder()
    assert f.load_nav_mesh(str(navigation_mesh_path(g)))
    if split=='val':
        from wifinav_position import sources
        rec=sources()[0][k]
        x=np.load(checked(BASE/'grids'/(k+'.npy'),rec['grid']))[:,::2]
    else:
        from wifinav_dense_radio import SOURCE
        x=read(SOURCE/'geo',k)[1]['ground']
    origin=x.min(axis=0)
    ij=np.rint((x-origin)/.02).astype(int)[:,::-1]
    mask=np.zeros(ij.max(axis=0)+1,bool)
    mask[tuple(ij.T)]=True
    rx=z['rx'][:,::2]
    assert len(rx)==mask[::5,::5].sum()
    def snap(q):
        a=f.snap_point(q.astype('f'))
        if abs(a[1]-y)<=tol and np.linalg.norm(a[::2]-q[::2])<=.025:
            return a.astype(float)
    p,mat,_=graph(mask,origin,y,snap,lambda a,b: legal(f,a,b,y,tol))
    delta,ix=cKDTree(rx).query(p[:,::2])
    assert delta.max()<=.025 and len(set(ix))==len(ix)
    return p,mat,ix,obstacles(mask,origin)


def measure(p,line,db):
    coords=p[line]
    d=np.linalg.norm(np.diff(coords,axis=0),axis=1)
    # Voronoi halves at screening resolution. Each full interior good cell
    # recovers the signal only when it spans >= 5 cm.
    ds=np.r_[d,0]*.5+np.r_[0,d]*.5
    pts=np.vstack((coords[:1],(coords[1:]+coords[:-1])*.5,coords[-1:]))
    v=db[line]
    weak=v<-75
    m=peak(pts[:,::2],weak,ds)
    return dict(length=float(d.sum()),line=line,exposed=float(ds[weak].sum()),low=m,high=m,
                cost=float(ds@(1.+weak+np.clip((-75-v)/10,0,1))))


def score(p,mat,near,db,bad,centers):
    assert np.isfinite(db[~bad]).all()
    rate=1.+(db<-75)+np.clip((-75-db)/10,0,1)
    # Exclude uncertain vertices from proposed detours; never count unknown as outage.
    rate[bad]=np.inf
    w=mat.copy()
    w.data*=.5*(np.repeat(rate,np.diff(w.indptr))+rate[w.indices])
    rows=[]
    for panel,line in near:
        r=dict(panel=panel,kind='unknown',obvious=False,material=False,alt=None)
        rows.append(r)
        if bad[line].any():
            continue
        a=r['base']=measure(p,line,db)
        if not a['exposed']:
            r.update(kind='same',alt=a)
            continue
        dist,pred=dijkstra(w,indices=line[0],return_predecessors=True)
        route=trace(pred,line[0],line[-1])
        assert route
        b=measure(p,route,db)
        assert abs(dist[line[-1]]-b['cost'])<TIE and b['length']>=a['length']-TIE
        if b['high']>min(a['high'],2)+1e-9:
            # No witness here, not a proof of infeasibility.
            r['kind']='over' if a['high']>2 else 'unknown'
        elif b['cost']>=a['cost']-TIE:
            r.update(kind='same',alt=a)
        else:
            r.update(classify(p,centers,a,b),alt=b)
    return stats(rows),[stats([v for v in rows if v['panel']==i]) for i in (0,1)]


def process(args):
    root,out,k=args
    src=root/'fresh'
    plan=load(src/'plan.json')
    pin=digest(src/'plan.json')
    checked(root/'geo/manifest.json',plan['geo'])
    p,mat,ix,centers=geometry(root,k,plan['split'])
    near=[(panel,line) for panel,_,line in pairs(mat,k)]
    assert near
    records=[]
    for i,job in enumerate(plan['jobs']):
        if job['key']!=k:
            continue
        path=src/str(i)
        meta=load(path/'done.json')
        assert meta['plan']==pin and meta['site']==job['site'] and meta['job']==i
        with np.load(checked(path/'signals.npz',meta['sha'])) as data:
            assert np.array_equal(data['used'],np.arange(job['n']))
            db=data['clean'][ix]
            u=data['mask'][ix]|~np.isfinite(db)
        report,panels=score(p,mat,near,db,u,centers)
        assert len(records)==job['j']
        records.append(dict(site=job['site'],stats=report,halves=panels,receipt=digest(path/'done.json'),
                            unstable=meta['uncertain'],missing=meta['unresolved']))
    j=select({i:r['stats'] for i,r in enumerate(records)})
    dest=out/(k+'.json')
    write(dest,dict(pin=pin,records=records,nomination=j))
    print(k,j,records[0]['stats']['change'],records[j]['stats']['change'],flush=True)
    return k,digest(dest)


def run(root,out):
    out.mkdir()
    plan=load(root/'fresh/plan.json')
    keys=sorted({r['key'] for r in plan['jobs']})
    with ProcessPoolExecutor(18) as pool:
        files=dict(pool.map(process,[(root,out,k) for k in keys]))
    write(out/'manifest.json',dict(split=plan['split'],commit=commit(),code=digest(Path(__file__)),
          files=files,scope='nomination only; no alternate found is not infeasibility'))
    print(digest(out/'manifest.json'))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
