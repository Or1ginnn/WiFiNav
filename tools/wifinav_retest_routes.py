"""Read-only Val retest. Repair graph = union of three saved routes plus local links."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from scipy.spatial import cKDTree

from wifinav_grid2 import checked, load, commit, write, digest
from wifinav_spatial import VAL, PIN, pieces
from wifinav_recovery import METRIC, score, task_run, EPS
from wifinav_reference_guard import verify
from wifinav_grid2_pipeline import spatial_pins
from wifinav_nav2 import source, verify_row
from wifinav_val2_review import HALTED_FILES
from wifinav_retest_radio import OLD
from wifinav_v2_routes import Field
from wifinav_v2_route5 import key

GATE='c783eb6ab405604786fac90d601550531d44926c8a4036337320ccee1fdf259c'


def repair(finder,rule,y,tol,field,mask,raw,task,prior,existing):
    lines=[task['local'],prior['route'],existing['route']]
    assert all([line[0],line[-1]]==[lines[0][0],lines[0][-1]] for line in lines)
    geo=lines[0]
    base=sorted(set(tuple(p) for line in lines[1:] for p in line)-set(map(tuple,geo)))
    points=np.array(base+list(map(tuple,geo)))
    ids={tuple(p):i for i,p in enumerate(points)}
    assert len(ids)==len(points)
    paths=[[ids[tuple(p)] for p in line] for line in lines]
    links={key(i,j) for seq in paths for i,j in zip(seq,seq[1:]) if i!=j}
    # The old points provide possible junctions. All new links must pass
    # bidirectional no-slide and native geodesic verification before use.
    links.update(cKDTree(points).query_pairs(.24))
    shared=field,mask,finder,rule,y,tol,points[:len(base)],[[] for _ in base],raw,.05
    entry=dict(row=prior['row'],reference_m=prior['reference_m'],path=paths[1],
               route=prior['route'],extra=sorted(links),blocked=[])
    result=task_run(shared,entry,task)
    result.update(reference_m=prior['reference_m'],vertices=len(points),edges=len(links))
    verify_row(field,raw,result)
    result['replay']=verify(field,mask,result)
    return result


def floor(job):
    import habitat_sim
    from objectnav_floor_protocol import SingleFloor
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_chords import install
    install(None)
    k,info,sha,pin,refs,out=job
    file=VAL/'fields'/(k+'.npz')
    field=Field(file,dict(sha256=sha))
    with np.load(file) as f:
        mask=f['uncertain']
    doc=load(checked(VAL/'navigation_cuda01'/(k+'.json'),pin))
    g,coarse,previous=source('val',k,info)
    targets={r['source_row']:r for r in g['tasks'] if r['floor']==k.split('.')[1]}
    y,tol=g['floors'][k.split('.')[1]]['y'],g['config']['floor_tolerance_m']
    finder=habitat_sim.PathFinder()
    mesh=navigation_mesh_path(g)
    assert finder.load_nav_mesh(str(mesh)) and digest(mesh)==doc['mesh']
    rule=SingleFloor(finder,y,tol,.2,500)
    rows=[]
    for old,prior in zip(doc['rows'],previous['tasks']):
        i=old['row']
        assert i==prior['row']
        p=pieces(np.array(old['route']),field.tree)
        same=score(p,field.db,mask)
        rev=score(tuple(a[::-1] for a in p),field.db,mask)
        assert abs(same['peak']-rev['peak'])<1e-7
        reason=refs[i]
        row=dict(key=k,row=i,original=old['peaks'][2],reason=reason,same=same)
        if reason!='consistent' or (old['lo'] is None)!=(same['verdict']=='pass') or same['peak']>old['hi']+EPS:
            solution=repair(finder,rule,y,tol,field,mask,targets[i],coarse['tasks'][str(i)],prior,old)
            row['solution']=solution
            print(k,i,reason,same['peak'],solution['replay']['peak'],flush=True)
        else:
            row['unchanged']=verify(field,mask,dict(old,metric=METRIC))
        rows.append(row)
    assert len(rows)==len(refs)==len(targets)
    write(out/(k+'.json'),rows)
    return k,digest(out/(k+'.json'))


def main(out):
    out.mkdir()
    m=load(checked(VAL/'manifest.json',PIN))
    grid=load(checked(VAL/'grid.json',m['grid']))['floors']
    stamps={p.stem:load(p)['sha'] for p in (VAL/'navigation_cuda01').glob('*.done')}
    assert hashlib.sha256(json.dumps(stamps,sort_keys=True).encode()).hexdigest()==HALTED_FILES
    refs=load(checked(OLD/'gate03/rows.json',GATE))
    with ProcessPoolExecutor(8) as workers:
        files=dict(workers.map(floor,[(k,v,m['files'][k]['sha'],stamps[k],
                   {r['row']:r['reason'] for r in refs if r['key']==k},out) for k,v in grid.items()]))
    rows=[r for k,h in files.items() for r in load(checked(out/(k+'.json'),h))]
    assert len(rows)==len(refs)==1000
    changed=[r for r in rows if 'solution' in r]
    def count(items):
        return dict(Counter(item['verdict'] for item in items))
    stats=dict(replanned=len(changed),same=count(r['same'] for r in rows),
        fixed=count(r['solution']['replay'] for r in changed),
        combined=count(r['solution']['replay'] if 'solution' in r else r['unchanged'] for r in rows),
        transitions=dict(Counter(r['same']['verdict']+'_'+r['solution']['replay']['verdict'] for r in changed)))
    write(out/'summary.json',dict(commit=commit(),metric=METRIC,code=spatial_pins(),signal=PIN,source=HALTED_FILES,
                                 gate=GATE,files=files,stats=stats))
    print(stats)


if __name__=='__main__':
    main(Path(sys.argv[1]))
