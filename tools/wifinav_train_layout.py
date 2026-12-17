"""Train-only placement feasibility. Keep synthetic OD probes separate from task scoring."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import hashlib
import sys

import numpy as np
from scipy import sparse
from scipy.spatial import cKDTree

from wifinav_grid2 import checked, digest, load, write, commit, ROOT, PINS
from wifinav_ap160 import BASE, PIN, WIRE, sample
from wifinav_detour import graph, obstacles, pairs, alternatives, enclosed
from wifinav_spatial import pieces

OLD = ROOT/'runtime/diagnostics/wifinav_ap160_20261214'
NEW = ROOT/'runtime/diagnostics/wifinav_v2_train10000_20261212'
SCHEDULE = '857d641e056fa534e7eb1632c5a4ddc8b2d6397a36e1359bf40c5ec987399777'
ARCHIVE = '53440979f8e89f1ff49f9c631574a990db9efb840fe3cd41a1c81a373bf76b5e'
SEED = 'wifinav-train-placement-01'


def freeze():
    dev = load(checked(OLD/'radio01/schedule.json',SCHEDULE))
    seen = {r['scene'] for r in load(checked(BASE/'audit_fix6_04/manifest.json',PIN))['scenes']}
    folder,sha = PINS['train']
    manifest = load(checked(NEW/folder/'manifest.json',sha))
    later = []
    eligible = {}
    for r in manifest['scenes']:
        s=r['scene']
        if r['partition']!='train' or s in seen or r['signal_label_exclusion']:
            continue
        def source(ext):
            name = f'radio02/{s}.{ext}.json'
            return load(checked(NEW/name,r['files'][name]))
        g = source('geometry')
        counts = Counter(t['floor'] for t in g['tasks'])
        fid = max(sorted(counts),key=counts.get)
        if counts[fid]>=10:
            eligible[s] = r
            later.append((source('radio')['floors'][fid]['cells'],s,fid,counts[fid]))
    items = [(f['stem'],True,f['rec'],len(f['rows'])) for f in dev['floors']]
    items.extend((s+'.'+fid,False,eligible[s],n) for _,s,fid,n in sample(later))
    assert len(set(k.split('.')[0] for k,_,_,_ in items))==20
    return items


def join(p,mat,index,line,centers,legal):
    """Add the two exact native endpoints. Only connect by short verified chords."""
    from scipy.sparse.csgraph import dijkstra
    from wifinav_detour import trace, sample as samples, separation
    route = np.array(line)
    start,end = route[[0,-1]]
    n = len(p)
    added = []
    for i,a in enumerate((start,end)):
        ids = index.query_ball_point(a[::2],.32)
        for j in sorted(ids,key=lambda j:np.linalg.norm(a-p[j])):
            gap = np.linalg.norm(a-p[j])
            if gap>1e-6 and legal(a,p[j]):
                added.append((n+i,j,gap))
    if len({u for u,_,_ in added})<2:
        return []
    ex = sparse.csr_matrix(([w for _,_,w in added],([u for u,_,_ in added],[v for _,v,_ in added])),
                           shape=(n+2,n+2))
    adj = sparse.block_diag([mat,sparse.csr_matrix((2,2))],format='csr')+ex+ex.T
    points = np.vstack([p,start,end])
    xz = points[:,::2]
    _,pred = dijkstra(adj,indices=n,return_predecessors=True)
    short = trace(pred,n,n+1)
    if not short:
        return []
    opts = [short]+[a for a,_,_ in alternatives(points,adj,cKDTree(xz),short,centers)]
    tree = cKDTree(samples(route[:,::2])[0])
    results = []
    for a in opts:
        gap = separation(tree,xz[a])
        if gap>=1:
            results.append((points[a],gap,enclosed(route[:,::2],xz[a],centers)))
    return results


def geometry(job):
    import habitat_sim
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_v2_routes import legal
    from audit_objectnav_benchmark import physical_check
    from wifinav_chords import cpu_cells
    dest,(key,dev,r,count)=job
    s,fid = key.split('.')
    root,wire = (BASE,WIRE) if dev else (NEW,'radio02')
    def source(name):
        return checked(root/name,r['files'][name])
    file = source(f'{wire}/{s}.geometry.json')
    g = load(file)
    assert g['split']=='train'
    finder=habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(g)))
    y,tol=g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    with np.load(source(f'{wire}/{key}.npz')) as z:
        rx = z['xyz']
    mask = finder.get_topdown_view(.02,y,tol).astype(bool)
    origin = np.array(finder.get_bounds()[0],dtype=float)[[0,2]]
    rr,cc = np.nonzero(mask)
    crop = mask[rr.min():rr.max()+1,cc.min():cc.max()+1]
    origin += .02*np.array([cc.min(),rr.min()])
    def snap(x):
        q=np.asarray(finder.snap_point(x.astype('f')),float)
        if np.isfinite(q).all() and abs(q[1]-y)<=tol and np.linalg.norm(x[::2]-q[::2])<=.025:
            return q
    def ok(a,b):
        return legal(finder,a,b,y,tol)
    p,mat,rejected = graph(crop,origin,y,snap,ok)
    index=cKDTree(p[:,::2])
    centers=obstacles(crop,origin)
    probes=[]
    for panel,band,line in pairs(mat,key,SEED):
        opts=list(alternatives(p,mat,index,line,centers))
        probes.append((line,opts))
    # Cache edge intersections without reading the archived radio values.
    tree=cKDTree(rx[:,::2])
    edges=sorted({tuple(sorted(e)) for line,opts in probes for a in [line]+[x[0] for x in opts]
                  for e in zip(a,a[1:])})
    cuts=cpu_cells(p,edges,tree,np.arange(len(rx)))
    def unpack(line):
        xyz=[p[line[0],::2]]
        ids,d=[],[]
        for i,j in zip(line,line[1:]):
            a=cuts[min(i,j),max(i,j)]
            dist=np.linalg.norm(p[i]-p[j])
            pos=0.
            for idx,length in (a if i<j else reversed(a)):
                pos+=length
                ids.append(int(idx))
                d.append(length)
                xyz.append((p[i]+(p[j]-p[i])*(pos/dist))[::2])
            assert abs(pos-dist)<1e-8
        return np.array(xyz),np.array(ids),np.array(d)
    paths=[]
    def encode(parts,gap=0,ids=()):
        a,b,c=parts
        assert len(b) and len(a)==len(b)+1
        paths.append((a,b,c))
        return dict(line=len(paths)-1,islands=list(ids),gap=gap)
    tests=[[encode(unpack(line))]+[encode(unpack(a),gap,ids) for a,gap,ids in opts]
           for line,opts in probes]
    rows=[]
    for t in g['tasks']:
        if t['floor']!=fid:
            continue
        native=t['native']
        physical_check(finder,native,y,tol)
        choices=join(p,mat,index,native,centers,ok)
        lines=[encode(pieces(np.array(native),tree))]
        for a,gap,ids in choices:
            assert np.array_equal(a[[0,-1]],np.asarray(native)[[0,-1]])
            lines.append(encode(pieces(a,tree),gap,ids))
        rows.append(dict(row=t['source_row'],lines=lines))
    assert len(rows)==count
    pool=source(s+'.pool.json')
    name=dest/(key+'.npz')
    with name.open('xb') as fp:
        np.savez_compressed(fp,rx=rx,ground=origin+.02*np.argwhere(crop)[:,::-1],
                            pts=np.vstack([a for a,_,_ in paths]),ids=np.concatenate([b for _,b,_ in paths]),
                            length=np.concatenate([d for _,_,d in paths]),offset=np.cumsum([0]+[len(b) for _,b,_ in paths]))
    record=dict(key=key,dev=dev,geometry=str(file.relative_to(ROOT)),sha=digest(file),
                pool=str(pool.relative_to(ROOT)),pool_sha=digest(pool),archive=digest(name),
                radio=str(source(f'{wire}/{key}.npz').relative_to(ROOT)),radio_sha=r['files'][f'{wire}/{key}.npz'],
                probes=tests,rows=rows,mesh=digest(navigation_mesh_path(g)),rejected=rejected)
    report=dest/(key+'.json')
    write(report,record)
    print(key,len(tests),sum(len(x)>1 for x in tests),sum(len(x['lines'])>1 for x in rows),count,flush=True)
    return key,digest(report)


def prepare(out):
    out.mkdir(parents=True)
    jobs=freeze()
    with ProcessPoolExecutor(12) as workers:
        files=dict(workers.map(geometry,[(out,job) for job in jobs]))
    write(out/'manifest.json',dict(commit=commit(),seed=SEED,source=[PIN,PINS['train'][1]],schedule=SCHEDULE,
                                   files=files))


if __name__=='__main__':
    prepare(Path(sys.argv[1]))
