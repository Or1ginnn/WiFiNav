"""CPU-only paired timing, no navigation labels or changed benchmark records."""
import argparse
import base64
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import resource
from time import perf_counter as now

import numpy as np
from wifinav_grid2 import PARENT, checked, digest, load, commit, write
from wifinav_continuous_audit import extend, task_run, key
from wifinav_v2_route5 import CONFIG, lattice

VAL = PARENT/'run01/val'
GRID = '1287f33bd41d08529c8e2ecedeb1ab6b7667ed0791bef17730db34794db6a958'
OLD = PARENT.parent/'wifinav_val_completion_20261214/check02'
PIN = 'a9d5bbaa750c232acfa6e2ed184cdf87704a59b85e75208eac6fb56ac6f4994c'


def bench(job):
    import habitat_sim
    from scipy.spatial import cKDTree
    from objectnav_floor_protocol import SingleFloor
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_v2_routes import Field
    out,stem,rec,cm = job
    started = now()
    scene,fid = stem.split('.')
    m = load(checked(OLD/'manifest.json',PIN))
    proto = load(checked(OLD/'protocol.json',m['protocol']))
    pins = proto['files'][scene]
    g = load(checked(OLD/'radio01'/(scene+'.geometry.json'),rec['sha']))
    name = 'routes02/'+scene+'.routes.json'
    coarse = load(checked(OLD/name,pins[name]))
    old = coarse['floors'][fid]
    name = 'radio01/'+stem+'.npz'
    field = Field(OLD/name,dict(sha256=pins[name]))
    assert np.isfinite(field.db).all()
    # Fixed spatial input for timing only. Use exactly the same 2 cm receiver
    # sites for both graph resolutions. Never publish the remapped 10 cm values.
    xyz = np.load(checked(VAL/'grids'/(stem+'.npy'),rec['grid']))
    near = field.tree.query(xyz[:,[0,2]])[1]
    field.db = field.db[near]
    field.tree = cKDTree(xyz[:,[0,2]])
    uncertain = np.zeros(len(xyz),bool)
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(g)))
    tol,y = g['config']['floor_tolerance_m'],rec['y']
    rule = SingleFloor(finder,y,tol,.2,500)
    floor = g['floors'][fid]
    CONFIG['grid_m'] = cm/100
    if cm==2:
        lower,_ = finder.get_bounds()
        view = finder.get_topdown_view(.02,y,tol)
        assert int(view.sum())==len(xyz)
        floor = dict(y=y,map=dict(meters_per_pixel=.02,height=view.shape[0],width=view.shape[1],
                     first_center_xz=[float(lower[0]),float(lower[2])],
                     walkable_bits=base64.b64encode(np.packbits(view).tobytes()).decode()))
    t0 = now()
    points,edges,tree = lattice(finder,floor,tol,old)
    t1 = now()
    adj = [[] for _ in points]
    extend(adj,points,field,[key(*e) for e in edges],set(),.05)
    t2 = now()
    base = len(old['points'])
    a = len(points)
    def remap(i):
        return i if i<base else a+i-base
    rows = []
    assert rec['rows']==proto['tasks'][stem]
    raw = {r['source_row']:r for r in g['tasks'] if r['floor']==fid}
    for row in rec['rows'][:3]:
        begin = now()
        task = coarse['tasks'][str(row)]
        local = task['local']
        edges_local = [key(remap(i),remap(j)) for i,j in task['edges']]
        edges_local.extend((a+i,a+i+1) for i in range(len(local)-1))
        for i,neighbors in enumerate(tree.query_ball_point(local,.105)):
            edges_local.extend((base+j,a+i) for j in neighbors)
        entry = dict(extra=edges_local,blocked=[],path=list(range(a,a+len(local))),
                     route=local,reference_m=raw[row]['spl_reference_m'],category=raw[row]['category'],row=row)
        ans = task_run((field,uncertain,finder,rule,y,tol,points,adj,raw[row],.05),entry,task)
        rows.append(dict(row=row,seconds=now()-begin,fallback=ans['lo'] is not None))
    report = dict(stem=stem,cm=cm,sites=len(xyz),nodes=len(points),edges=len(edges),
                  setup_s=t0-started,graph_s=t1-t0,edge_s=t2-t1,tasks=rows,
                  total_s=now()-started,peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
    write(out/f'{stem}.{cm}.json',report)
    print(stem,cm,round(report['total_s'],2),round(report['peak_mib']),flush=True)
    return report


def main(out):
    assert __debug__ and out.parent==PARENT
    floors = load(checked(VAL/'grid.json',GRID))['floors']
    order = sorted(floors,key=lambda k:(floors[k]['n'],k))
    picks = [order[i] for i in (7,37,67)]
    out.mkdir()
    write(out/'config.json',dict(commit=commit(),script=digest(Path(__file__)),grid=GRID,
          channel=PIN,picks=picks,workers=6,proxy='nearest_10cm_values_on_2cm_sites_timing_only'))
    with ProcessPoolExecutor(6) as pool:
        data = list(pool.map(bench,[(out,k,floors[k],cm) for k in picks for cm in [5,2]]))
    summary = {}
    for cm in [5,2]:
        jobs = [v for v in data if v['cm']==cm]
        assert len(jobs)==3 and sum(len(v['tasks']) for v in jobs)==9
        # Each size stratum contributes its actual site and task counts.
        work = []
        for i,r in enumerate(jobs):
            for k in order[25*i:25*(i+1)]:
                n = floors[k]['n']/r['sites']
                tasks = len(floors[k]['rows'])
                work.append(r['setup_s']+(r['graph_s']+r['edge_s'])*n+
                            tasks*np.mean([t['seconds'] for t in r['tasks']])*n)
        loads = [0.]*8
        for s in sorted(work,reverse=True):
            loads[loads.index(min(loads))] += s
        summary[cm] = dict(paired_cpu_s=sum(r['total_s'] for r in jobs),
                           serial_s=sum(work),eight_workers_s=max(loads),
                           max_mib=max(v['peak_mib'] for v in jobs))
    write(out/'summary.json',summary)
    write(out/'manifest.json',{p.name:digest(p) for p in sorted(out.glob('*.json'))})
    print(summary)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    main(cli.parse_args().out.resolve())
