"""Offline 2 cm reference construction. Only accept the frozen grid2 radio output."""
import base64
import math
from pathlib import Path
import numpy as np

from wifinav_grid2 import ROOT, STEP, INDEX, PINS, checked, digest, load, write, archive
from wifinav_continuous import LIMIT, PRECISION, guarded_peak
from wifinav_recovery import extend, task_run, METRIC, EPS, score, pieces
from wifinav_v2_route5 import CONFIG, key, lattice, measure, shortcuts
from check_wifinav_cell_boundaries import cells

RECOVERY = .05  # physical recovery distance, independent of graph sampling
PASSES = 2


def source(split, stem, rec):
    scene, fid = stem.split('.')
    ref = load(INDEX)[split]
    prior = ROOT/ref['root']
    pins = load(checked(prior/'manifest.json',ref['manifest']))
    proto = load(checked(prior/'protocol.json',pins['protocol']))
    base = ROOT/proto['source']
    folder, sha = PINS[split]
    src = load(checked(base/folder/'manifest.json',sha))
    record, = [r for r in src['scenes'] if r['scene']==scene]
    name = src['routes_dir']+'/'+scene+'.routes.json'
    coarse = load(checked(base/name,record['files'][name]))
    old = load(checked(prior/(stem+'.json'),pins['files'][stem]))
    g = load(checked(ROOT/rec['geometry'],rec['sha']))
    assert g['split']==split and old['scene']==scene and old['floor']==fid
    assert [r['row'] for r in old['tasks']]==rec['rows']==proto['tasks'][stem]
    return g, coarse, old


def floor_graph(g, fid, coarse, xyz, field):
    import habitat_sim
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from objectnav_floor_protocol import SingleFloor
    finder = habitat_sim.PathFinder()
    mesh = navigation_mesh_path(g)
    assert finder.load_nav_mesh(str(mesh))
    y, tol = g['floors'][fid]['y'], g['config']['floor_tolerance_m']
    rule = SingleFloor(finder,y,tol,.2,500)
    lower,_ = finder.get_bounds()
    mask = finder.get_topdown_view(STEP,y,tol)
    r,c = np.nonzero(mask)
    assert np.array_equal(field.tree.data,xyz[:,[0,2]]) and len(r)==len(field.db)
    assert np.array_equal(xyz[:,0],float(lower[0])+c*STEP) and np.all(xyz[:,1]==y)
    assert np.array_equal(xyz[:,2],float(lower[2])+r*STEP)
    raster = dict(y=y,map=dict(meters_per_pixel=STEP,height=mask.shape[0],width=mask.shape[1],
                  first_center_xz=[float(lower[0]),float(lower[2])],
                  walkable_bits=base64.b64encode(np.packbits(mask).tobytes()).decode()))
    old = coarse['floors'][fid]
    cfg = CONFIG.copy()
    try:
        CONFIG.update(grid_m=STEP,radio_m=STEP)
        p, edges, tree = lattice(finder,raster,tol,old)
    finally:
        CONFIG.update(cfg)
    adj = [[] for _ in p]
    extend(adj,p,field,[key(*e) for e in edges],set(),RECOVERY)
    return (finder,rule,y,tol,p,adj,tree,len(old['points'])),edges,digest(Path(mesh))


def proposals(p, path):
    # Bound visibility work independently of grid density. Always keep turns
    # of the native/prior paths by retaining their original edges separately.
    anchors = [path[0]]
    distance = 0.
    for u,v in zip(path,path[1:]):
        distance += math.dist(p[u],p[v])
        if distance >= .35 or v==path[-1]:
            anchors.append(v)
            distance = 0.
    return set(shortcuts(p,anchors))


def plan_one(shared, field, uncertain, raw, task, prior):
    finder,rule,y,tol,base,adj,tree,offset = shared
    # Keep the prior route as legal comparison edges for this episode only.
    old = np.asarray(prior['route'])
    local = np.asarray(task['local'])
    assert np.array_equal(old[[0,-1]],local[[0,-1]])
    assert prior['row']==raw['source_row'] and prior['reference_m']==raw['spl_reference_m']
    points = np.vstack((base,old[1:-1]))
    a = len(points)
    full = np.vstack((points,local))
    prev = [a,*range(len(base),a),len(full)-1]
    def remap(i):
        return i if i<offset else a+i-offset
    links = {key(remap(i),remap(j)) for i,j in task['edges']}
    links.update((i,i+1) for i in range(a,len(full)-1))
    links.update(key(u,v) for u,v in zip(prev,prev[1:]))
    for i,near in enumerate(tree.query_ball_point(full[len(base):],.105)):
        links.update((offset+v,len(base)+i) for v in near)
    data = (field,uncertain,finder,rule,y,tol,points,adj+[[] for _ in old[1:-1]],raw,RECOVERY)
    entry = dict(row=prior['row'],category=raw['category'],path=prev,route=prior['route'],
                 reference_m=prior['reference_m'],blocked=[])
    for iteration in range(PASSES+1):
        entry['extra'] = sorted(links)
        result = task_run(data,entry,task)
        if iteration==PASSES:
            break
        more = proposals(full,result['path'])-links
        more = {(u,v) for u,v in more if v>=len(base) or
                not any(e[0]==v for e in adj[u])}
        if not more:
            break
        links.update(more)
        entry['blocked'] = sorted(set(entry['blocked'])|set(result['rejected']))
    result.update(extra=entry['extra'],blocked=sorted(set(entry['blocked'])|set(result['rejected'])),
                  reference_m=entry['reference_m'],passes=iteration)
    return result


def verify_row(field, raw, result):
    route = np.asarray(result['route'])
    assert np.array_equal(route[[0,-1]],np.asarray(raw['native'])[[0,-1]])
    assert result['reference_m']==raw['spl_reference_m'] and result['category']==raw['category']
    assert np.isfinite(route).all() and result['new']==measure(field,route)
    assert result['new']['no_path']==0 and result['new']['length']>0
    if result.get('metric')==METRIC:
        peak = score(pieces(route,field.tree),field.db,np.zeros(len(field.db),bool))['peak']
        eps = EPS
    else:
        # Read-only replay of old archives. Publication requires METRIC below.
        assert 'metric' not in result
        parts = cells(route,[(i,i+1) for i in range(len(route)-1)],field.tree,field.db)
        peak = guarded_peak((item for v in parts.values() for item in v),RECOVERY)
        eps = 0.
    assert peak==result['peaks'][2] and peak<=result['hi']+1e-9
    lo = result['lo']
    assert (lo is None)==(peak<=LIMIT+eps)
    assert (lo is None and result['hi']==LIMIT) or (lo is not None and LIMIT<=lo<result['hi']<=lo+PRECISION)
    return peak


def compute_floor(split, stem, rec, field, xyz, uncertain, dest, context, limit=None):
    g,coarse,old = source(split,stem,rec)
    fid = stem.split('.')[1]
    raw = {r['source_row']:r for r in g['tasks'] if r['floor']==fid}
    assert set(raw)==set(rec['rows']) and len(uncertain)==len(xyz)
    assert np.isfinite(field.db).all()
    shared,edges,mesh = floor_graph(g,fid,coarse,xyz,field)
    graph = dest/(stem+'.npz')
    graph_sha = archive(graph,points=shared[4],edges=np.asarray(edges,dtype='i4'))
    rows = []
    for prior in old['tasks'][:limit]:
        row = prior['row']
        task = coarse['tasks'][str(row)]
        result = plan_one(shared,field,uncertain,raw[row],task,prior)
        verify_row(field,raw[row],result)
        rows.append(result)
    report = dict(context=context,stem=stem,mesh=mesh,graph=graph_sha,partition=rec['partition'],
                  exclusion=rec['exclusion'],ap=rec['ap'],nodes=len(shared[4]),edges=len(edges),rows=rows)
    path = dest/(stem+'.json')
    write(path,report)
    return digest(path)


def job(args):
    from wifinav_v2_routes import Field
    split,stem,rec,folder,sha,dest,context = args
    target = dest/(stem+'.json')
    marker = dest/(stem+'.done')
    if marker.exists():
        pin = load(marker)['sha']
        report = load(checked(target,pin))
        checked(dest/(stem+'.npz'),report['graph'])
        assert report['context']==context and [r['row'] for r in report['rows']]==rec['rows']
        return stem,pin
    path = folder/'fields'/(stem+'.npz')
    field = Field(path,dict(sha256=sha))
    with np.load(path) as data:
        xyz,uncertain = data['xyz'],data['uncertain']
    assert np.array_equal(xyz,np.load(checked(folder/'grids'/(stem+'.npy'),rec['grid'])))
    pin = compute_floor(split,stem,rec,field,xyz,uncertain,dest,context)
    write(marker,dict(sha=pin))
    print('routes',stem,len(rec['rows']),pin,flush=True)
    return stem,pin
