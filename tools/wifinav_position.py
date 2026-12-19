"""All-floor placement audit. The geometry-only proposal list is independent of Val routes."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path
import sys

import numpy as np
from scipy.spatial import cKDTree
from wifinav_ap_preview import collect, PIN, PROBE, HEIGHT, CLEAR
from wifinav_detour import BASE, ROOT, obstacles
from wifinav_grid2 import checked, digest, load, write, commit, archive
from wifinav_link import (Engine, build, SPEC, matrix, weights, row, traversable, attach,
                          floor_map, pack, TIE)
from wifinav_trade_review import summary

SCREEN = ROOT/'runtime/diagnostics/wifinav_detour_20261217/evidence02.json'


def sources():
    m = load(checked(BASE/'manifest.json',PIN))
    grid = load(checked(BASE/'grid.json',m['grid']))['floors']
    assert set(grid)==set(m['files']) and len(grid)==75
    return grid,m['files']


def decision(group, old, candidates):
    if old['failed']:
        return 'repair' if candidates else 'blocked'
    if group in ('probe','bottleneck'):
        return 'compare' if candidates else 'no_candidate'
    if group in ('limited','keep','mixed'):
        return group
    raise ValueError(group)


def sites(out):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(5)
    from wifinav_val_complete import BASE as val, SETTINGS
    grid,_ = sources()
    screens = load(checked(SCREEN,PROBE))['floors']
    data = load(checked(val/'audit01/manifest.json', SETTINGS['source']))
    records = {s['scene']:s['files'] for s in data['scenes']}
    out.mkdir()
    results = {}
    for k,info in grid.items():
        result = collect(k,records,info,BASE)
        old,*candidates = result['points']
        assert old['xyz']==info['ap'] and all(not x['failed'] for x in candidates)
        group = screens[k]['group']
        status = decision(group,old,candidates)
        result.update(group=group,status=status,points=[old]+(candidates if status in ('repair','compare') else []))
        write(out/(k+'.json'),result)
        results[k]=result
        print(k,status,len(result['points']),old['failed'],flush=True)
    write(out/'sites.json',dict(commit=commit(),manifest=PIN,probe=PROBE,height=HEIGHT,
          clearance=CLEAR,source=SETTINGS['source'],floors=results))
    print(Counter(v['status'] for v in results.values()),digest(out/'sites.json'))


def scene(info):
    import habitat_sim
    from solve_objectnav_rssi_graph import navigation_mesh_path
    g = load(checked(ROOT/info['geometry'],info['sha']))
    assert g['split']=='val'
    finder=habitat_sim.PathFinder()
    path=navigation_mesh_path(g)
    assert finder.load_nav_mesh(str(path))
    return g,finder,digest(Path(path))


def graph(finder,xyz,y,tol):
    from wifinav_dense_paths import edges
    p = np.array([finder.snap_point(q) for q in xyz.astype('f')],float)
    p[(abs(p[:,1]-y)>tol)|(np.linalg.norm(p[:,::2]-xyz[:,::2],axis=1)>.025)]=np.nan
    e,_=edges(xyz,p)
    return p,traversable(finder,p,e)


def evaluator(finder,y,tol,p,e,xyz,db,u,so,*,floor_xyz=None):
    from wifinav_v2_routes import legal
    engine = Engine(so,False)
    tree = cKDTree(xyz[:,::2])
    # A sparse pilot signal field must not change the navigation obstacles.
    ground=tree.data if floor_xyz is None else floor_xyz[:,::2]
    grid=floor_map(ground)
    origin=np.array(grid['origin'])
    ij=np.rint((ground-origin)/.02).astype(int)[:,::-1]
    mask=np.zeros(grid['shape'],bool)
    mask[tuple(ij.T)]=True
    centers=obstacles(mask,origin)
    @lru_cache(None)
    def shared(worst):
        v=np.where(u,-85. if worst else -75.,db)
        return v,weights(engine,p,e,tree,v)

    @lru_cache(None)
    def edge(a,b):
        return legal(finder,p[a],p[b],y,tol)

    def solve(pt,edges,s,t):
        def valid(a,b):
            if max(a,b)<len(p):
                return edge(min(a,b),max(a,b))
            return legal(finder,pt[a],pt[b],y,tol)
        def net(worst):
            v,w=shared(worst)
            if len(edges)>len(e):
                w=np.r_[w,weights(engine,pt,edges[len(e):],tree,v)]
            return v,matrix(edges,w,len(pt))
        return row(pt,edges,s,t,net,valid,centers,tree,db,u,engine)
    return solve


def tasks(finder,y,tol,p,e,src,solve):
    from wifinav_v2_routes import legal
    from objectnav_floor_protocol import SingleFloor
    from audit_objectnav_benchmark import physical_check
    rule=SingleFloor(finder,y,tol,.2,500)
    for no,t in enumerate(src,1):
        native=np.asarray(t['native'])
        physical_check(finder,native.tolist(),y,tol)
        assert rule.is_stop(native[-1],np.asarray(t['verified_viewpoints_xyz']))
        pt,edges,geo=attach(p,e,native)
        edges=np.vstack((e,traversable(finder,pt,edges[len(e):])))
        r=solve(pt,edges,geo[0],geo[-1])
        if r['base']:
            assert np.array_equal(np.asarray(r['base']['points'])[[0,-1]],native[[0,-1],::2])
            if all(legal(finder,a,b,y,tol) for a,b in zip(native,native[1:])):
                assert r['base']['length']<=np.linalg.norm(np.diff(native,axis=0),axis=1).sum()+TIE
        r.update(number=no,cat=t['category'],native=native[:,::2].tolist(),spl=t['spl_reference_m'])
        yield t['source_row'],r


def audit(args):
    out,k,info,rec=args
    g,finder,mesh=scene(info)
    fid=k.split('.')[1]
    y,tol=g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    assert g['floors'][fid]['candidates'][0]['xyz']==info['ap']==rec['ap']
    with np.load(checked(BASE/'fields'/(k+'.npz'),rec['sha'])) as z:
        xyz,db,u=z['xyz'],z['clean'],z['uncertain']
    assert np.array_equal(xyz,np.load(checked(BASE/'grids'/(k+'.npy'),info['grid'])))
    assert len(db)==info['n'] and np.isfinite(db).all()
    p,e=graph(finder,xyz,y,tol)
    h=archive(out/(k+'.npz'),p=p,edges=e)
    solve=evaluator(finder,y,tol,p,e,xyz,db,u,out/'segments.so')
    src=[t for t in g['tasks'] if t['floor']==fid]
    assert len(src)==len(info['rows']) and {t['source_row'] for t in src}==set(info['rows'])
    rows={}
    for i,r in tasks(finder,y,tol,p,e,src,solve):
        rows[i]=r
        print(k,i,r['kind'],r['reason'],flush=True)
    dest=out/(k+'.json')
    write(dest,dict(key=k,plan=digest(out/'plan.json'),mesh=mesh,graph=h,field=rec['sha'],rows=rows))
    return k,digest(dest)


def original(out):
    grid,records=sources()
    out.mkdir()
    build(out/'segments.so',False)
    write(out/'plan.json',dict(commit=commit(),manifest=PIN,spec=SPEC,code=digest(Path(__file__)),mode='audit_A'))
    files,errors={},{}
    with ProcessPoolExecutor(24) as pool:
        jobs={pool.submit(audit,(out,k,grid[k],records[k])):k for k in sorted(grid,key=lambda x:-grid[x]['n'])}
        for f in as_completed(jobs):
            try:
                k,h=f.result()
                files[k]=h
            except Exception as exc:
                errors[jobs[f]]=str(exc)
                print('ERROR',jobs[f],repr(exc),exc.__cause__,flush=True)
    write(out/'manifest.json',dict(plan=digest(out/'plan.json'),files=files,errors=errors))
    assert set(files)==set(grid)
    print(digest(out/'manifest.json'))


if __name__=='__main__':
    {'sites':sites,'original':original}[sys.argv[1]](Path(sys.argv[2]))
