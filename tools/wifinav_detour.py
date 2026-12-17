"""Geometry-only floor probes and evidence from a fixed, previously computed radio field."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import math
import multiprocessing as mp
from pathlib import Path

import numpy as np
from scipy import ndimage, sparse
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

STEP = .02
STRIDE = 5
SEED = 'wifinav-floor-probe-01'
RADIO = 'e8386e64d01e7a6c318981cba8d8df5d1096ef7f58a056fa375e1781cd7e51b9'
ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'runtime/diagnostics/wifinav_grid2_20261215/run01/val'


def obstacles(mask,origin):
    """One interior witness per enclosed non-walkable island, ignoring pinholes."""
    labels,n = ndimage.label(~np.pad(mask,1),structure=np.ones((3,3)))
    centers=[]
    for i,sl in enumerate(ndimage.find_objects(labels),1):
        if i==labels[0,0] or min(s.stop-s.start for s in sl)<11:
            continue
        radius=ndimage.distance_transform_edt(np.pad(labels[sl]==i,1))
        if radius.max()*STEP<.12:
            continue
        r,c=np.unravel_index(radius.argmax(),radius.shape)
        centers.append(origin+STEP*np.array([c+sl[1].start-2,r+sl[0].start-2]))
    return np.array(centers).reshape(-1,2)


def enclosed(a,b,centers):
    # Odd crossings of the closed walk with a horizontal ray from each witness.
    if not len(centers):
        return []
    p=np.vstack((a,b[-2::-1]))
    x,y=p[:-1].T
    u,v=p[1:].T
    hits=[]
    for i,(cx,cy) in enumerate(centers):
        ok=(y>cy)!=(v>cy)
        if np.count_nonzero(x[ok]+(cy-y[ok])*(u[ok]-x[ok])/(v[ok]-y[ok])>cx)%2:
            hits.append(i)
    return hits


def graph(mask,origin,y,snap,legal):
    # Geometry only. Keep snapped positions, reject gaps, diagonal corner cuts
    # and all physical shortcuts rejected by Habitat in either direction.
    ids={}
    pts=[]
    for r,c in np.argwhere(mask[::STRIDE,::STRIDE]):
        r,c=int(r),int(c)
        x,z=origin+STEP*STRIDE*np.array([c,r])
        p=snap(np.array([x,y,z]))
        if p is not None:
            ids[r,c]=len(pts)
            pts.append(p)
    p=np.asarray(pts)
    edges=[]
    rejected=0
    for (r,c),i in ids.items():
        for dr,dc in [(0,1),(1,0),(1,1),(1,-1)]:
            j=ids.get((r+dr,c+dc))
            if j is None or (dr*dc and ((r,c+dc) not in ids or (r+dr,c) not in ids)):
                continue
            if not all(mask[STRIDE*r+dr*t,STRIDE*c+dc*t] for t in range(1,STRIDE)):
                continue
            if legal(p[i],p[j]):
                edges.append((i,j))
            else:
                rejected+=1
    assert edges
    i,j=np.array(edges).T
    w=np.linalg.norm(p[i]-p[j],axis=1)
    assert np.all(w>0)
    mat=sparse.csr_matrix((w,(i,j)),shape=(len(p),len(p)))
    return p,mat+mat.T,rejected


def trace(pred,s,t):
    path=[int(t)]
    while path[-1]!=s:
        k=int(pred[path[-1]])
        if k<0:
            return []
        path.append(k)
    assert len(path)==len(set(path))
    return path[::-1]


def pairs(mat,key,seed_name=SEED):
    # Two deterministic panels with disjoint source nodes, no duplicated OD pair.
    seed=int(hashlib.sha256((seed_name+key).encode()).hexdigest()[:16],16)
    rng=np.random.default_rng(seed)
    starts=rng.permutation(mat.shape[0])[:128]
    seen=set()
    for i,s in enumerate(starts):
        s=int(s)
        d,pred=dijkstra(mat,indices=s,return_predecessors=True)
        bins=[np.flatnonzero((d>=lo)&(d<hi)) for lo,hi in ((2,5),(5,10),(10,np.inf))]
        for offset in range(3):
            group=(i//2+offset)%3
            targets=bins[group]
            if not len(targets):
                continue
            for t in rng.permutation(targets):
                k=tuple(sorted((s,int(t))))
                if k not in seen:
                    seen.add(k)
                    yield i%2,group,trace(pred,s,t)
                    break
            else:
                continue
            break


def sample(p):
    lengths=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
    d=np.linspace(0,lengths[-1],1+math.ceil(lengths[-1]/.01))
    return np.stack([np.interp(d,lengths,col) for col in p.T],axis=1),d


def separation(tree,detour):
    xz,d=sample(detour)
    mask=tree.query(xz)[0]>=.5
    changes=np.diff(np.r_[0,mask,0])
    i=np.flatnonzero(changes==1)
    j=np.flatnonzero(changes==-1)
    return float(max(d[j-1]-d[i],default=0.))


def alternatives(p,mat,index,base,centers):
    """Temporary exclusion disks on the shorter path; no radio or task labels."""
    xz=p[:,[0,2]]
    line=xz[base]
    tree=cKDTree(sample(line)[0])
    cut=set()
    length=np.r_[0,np.cumsum(np.linalg.norm(np.diff(line,axis=0),axis=1))]
    for f in (.5,.33,.67):
        center=line[np.argmin(abs(length-f*length[-1]))]
        nodes=index.query_ball_point(center,.9)
        if base[0] in nodes or base[-1] in nodes:
            continue
        # Blocking outgoing arcs suffices for non-endpoint removals.
        m=mat.copy()
        for j in nodes:
            m.data[m.indptr[j]:m.indptr[j+1]]=np.inf
        _,pred=dijkstra(m,indices=base[0],return_predecessors=True)
        alt=trace(pred,base[0],base[-1])
        if not alt or tuple(alt) in cut:
            continue
        cut.add(tuple(alt))
        gap=separation(tree,xz[alt])
        if gap>=1:
            yield alt,gap,enclosed(line,xz[alt],centers)


def evaluate(parts):
    from wifinav_continuous import guarded_peak
    def score(replace):
        return guarded_peak(((replace if flag and replace is not None else db,d)
                             for db,d,flag in parts),.05)
    peak=score(None)
    uncertain=any(v[2] for v in parts)
    low,high=(score(-60.),score(-90.)) if uncertain else (peak,peak)
    assert low-1e-8<=peak<=high+1e-8
    return dict(length=math.fsum(v[1] for v in parts),peak=peak,low=low,high=high,
                state='pass' if high<=1.95 else 'over' if low>2.05 else 'border')


def summarize(rows):
    # Each OD contributes at most once, irrespective of how many alternatives
    # share a corridor. An already useful AP is retained conservatively.
    for r in rows:
        a=r['base']['state']
        b={v['state'] for v in r['choices'] if v['islands']}
        r['label']=('open' if r['choices'] else 'none') if not b else (
            'gain' if a=='over' and 'pass' in b else
            'loss' if a=='pass' and 'over' in b else
            'same' if a=='pass' and b=={'pass'} else
            'weak' if a=='over' and b=={'over'} else 'border')
    counts={k:sum(r['label']==k for r in rows)
            for k in ('gain','loss','same','weak','border','open','none')}
    def support(label):
        return [sum(r['panel']==j and r['label']==label for r in rows) for j in (0,1)]
    # Pre-screen only, not an AP selection or claim that relocation will help.
    if counts['gain']:
        group='keep'
    elif min(support('same'))>=2:
        group='probe'
    elif min(support('weak'))>=2:
        group='bottleneck'
    elif counts['loss']:
        group='contrast'
    else:
        group='limited'
    return dict(counts=counts,group=group,same=support('same'),weak=support('weak'),
                islands=len({h for r in rows for a in r['choices'] for h in a['islands']}))


def run_floor(job):
    import habitat_sim
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_v2_routes import legal,Field
    from wifinav_grid2 import checked,digest,load
    from wifinav_chords import cpu_cells
    from wifinav_v2_train import save
    key,rec,pin,dest,seed=job
    g=load(checked(ROOT/rec['geometry'],rec['sha']))
    mesh=navigation_mesh_path(g)
    finder=habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(mesh))
    y,tol=rec['y'],g['config']['floor_tolerance_m']
    xyz=np.load(checked(BASE/'grids'/(key+'.npy'),rec['grid']))
    mask=finder.get_topdown_view(STEP,y,tol).astype(bool)
    origin=np.array(finder.get_bounds()[0],dtype=float)[[0,2]]
    assert np.array_equal(xyz[:,[0,2]],origin+np.argwhere(mask)[:,::-1]*STEP)
    rr,cc=np.where(mask)
    crop=mask[rr.min():rr.max()+1,cc.min():cc.max()+1]
    origin+=STEP*np.array([cc.min(),rr.min()])
    def snap(x):
        q=np.asarray(finder.snap_point(x.astype('f')),float)
        if np.isfinite(q).all() and abs(q[1]-y)<=tol and math.dist(x[[0,2]],q[[0,2]])<=.025:
            return q
    p,mat,rejected=graph(crop,origin,y,snap,lambda a,b:legal(finder,a,b,y,tol))
    index=cKDTree(p[:,[0,2]])
    centers=obstacles(crop,origin)
    planned=[]
    for panel,band,path in pairs(mat,key,seed):
        planned.append((panel,band,path,list(alternatives(p,mat,index,path,centers))))
    # Only now open the measurement file; RSSI does not affect either route.
    filename=BASE/'fields'/(key+'.npz')
    field=Field(filename,dict(sha256=pin))
    with np.load(filename) as z:
        assert np.array_equal(xyz,z['xyz'])
        uncertainty=z['uncertain']
    assert np.isfinite(field.db).all()
    used={tuple(sorted(edge)) for _,_,path,alts in planned for line in [path]+[a[0] for a in alts]
          for edge in zip(line,line[1:])}
    pieces=cpu_cells(p,sorted(used),field.tree,np.arange(len(xyz)))
    def route(line):
        parts=[]
        for u,v in zip(line,line[1:]):
            seq=pieces[min(u,v),max(u,v)]
            parts.extend((field.db[int(k)],d,uncertainty[int(k)]) for k,d in
                         (seq if u<v else reversed(seq)))
        out=evaluate(parts)
        assert abs(out['length']-np.linalg.norm(np.diff(p[line],axis=0),axis=1).sum())<1.e-7
        return dict(out,ids=line)
    rows=[]
    for panel,band,path,alts in planned:
        rows.append(dict(panel=panel,band=band,base=route(path),
                         choices=[dict(route(a),gap=gap,islands=ids) for a,gap,ids in alts]))
    summary=summarize(rows)
    file=dest/(key+'.json')
    save(file,dict(key=key,mesh=digest(mesh),field=pin,nodes=p.tolist(),obstacles=centers.tolist(),
                   edges=mat.nnz//2,rejected=rejected,rows=rows,summary=summary))
    print(key,len(rows),summary['group'],flush=True)
    return key,digest(file)


def main():
    from wifinav_grid2 import checked,digest,load
    from wifinav_v2_train import save,commit
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--workers',type=int,default=10)
    parser.add_argument('--confirm',action='store_true')
    args=parser.parse_args()
    dest=args.output.resolve()
    assert (ROOT/'runtime/diagnostics') in dest.parents
    radio=load(checked(BASE/'manifest.json',RADIO))
    grid=load(checked(BASE/'grid.json',radio['grid']))
    floors=grid['floors']
    assert grid['step']==STEP and set(floors)==set(radio['files']) and len(floors)==75
    dest.mkdir(parents=True)
    seed='wifinav-floor-probe-02' if args.confirm else SEED
    config=dict(commit=commit(),source=digest(Path(__file__)),radio=RADIO,grid=radio['grid'],
                seed=seed,step=STEP,stride=STRIDE,pairs=128,radius=.9,fractions=[.5,.33,.67],
                separation=.5,span=1.,island_radius=.12,margin=.05,recovery=.05,limit=2.)
    save(dest/'config.json',config)
    jobs=[(k,floors[k],radio['files'][k]['sha'],dest,seed) for k in
          sorted(floors,key=lambda k:-floors[k]['n'])]
    with ProcessPoolExecutor(args.workers,mp_context=mp.get_context('spawn')) as pool:
        pins=dict(pool.map(run_floor,jobs))
    assert set(pins)==set(floors) and digest(Path(__file__))==config['source']
    save(dest/'manifest.json',dict(config=digest(dest/'config.json'),files=pins))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    main()
