"""Look for a shorter feasible witness on the same side of the corridor, pair 92."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import numpy as np
from scipy.spatial import cKDTree
from wifinav_branch_case import BATCH,SRC,KEY,read,load,checked,sites,nav,digest,commit,archive,write,grouping,compute,validate
from wifinav_grid2 import ranges

CASE=BATCH.parent/'case01'
SEED='94b272f13db372bdb0025b451439cab7062b87bc9fd06303bc5ff4d4ff60a125'
SUMMARY='8c519ef16e24cf89a97426979c8036b8d3885ebd0b290d1e731bd3539da341f7'


def setup():
    from wifinav_chords import cpu_cells
    cfg=load(checked(CASE/'plan.json',SEED))
    _,z=read(SRC,KEY)
    p,e=z['p'],z['ij']
    tree=cKDTree(z['xyz'][:,::2])
    dist=cKDTree(p[cfg['line']][:,::2]).query(np.nan_to_num(p[:,::2]))[0]
    edges=e[(dist[e]<=.48).all(axis=1)]
    cells=cpu_cells(p,list(map(tuple,edges)),tree,np.arange(len(tree.data)))
    ids=sorted({int(k) for parts in cells.values() for k,d in parts}-set(cfg['ids']))
    return cfg,z,tree,cells,ids


def prepare(folder):
    folder.mkdir()
    cfg,z,tree,cells,ids=setup()
    write(folder/'plan.json',dict(source=SEED,previous=SUMMARY,job=cfg['jobs'][1],commit=commit(),
             radius=.48,edges=len(cells),ids=ids))
    print(len(ids),digest(folder/'plan.json'))


def run(folder):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    cfg=load(folder/'plan.json')
    pin=digest(folder/'plan.json')
    _,g,fid,jobs=sites()
    assert cfg['commit']==commit() and jobs[1]==cfg['job']
    g['floors'][fid]['candidates']=[jobs[1]['site']]
    _,z=read(SRC,KEY)
    xyz=z['xyz'][cfg['ids']]
    with TemporaryDirectory(dir=folder) as tmp,grouping('pair'):
        world,structure=make_scene(g,Path(tmp))
        for a,b in ranges(len(xyz)):
            sub=folder/str(a)
            try:
                sub.mkdir()
            except FileExistsError:
                continue
            data,stats=compute(world,g,fid,xyz[a:b])
            write(sub/'done.json',dict(start=a,end=b,counts=validate(data,b-a),stats=stats,
                    sha=archive(sub/'rx.npz',**data),plan=pin,gpu=os.environ['CUDA_VISIBLE_DEVICES']))
            print(a,b,flush=True)


def check(folder):
    from wifinav_trade import Network,evaluate
    from wifinav_dense_check import block
    from wifinav_v2_routes import legal
    cfg,z,tree,cells,ids=setup()
    pin=digest(folder/'plan.json')
    assert load(folder/'plan.json')['ids']==ids
    p=z['p']
    db=np.full(len(tree.data),np.nan)
    u=np.ones(len(db),bool)
    job=cfg['jobs'][1]
    db[cfg['ids']],u[cfg['ids']],h=block(CASE/str(job['j']),SEED,dict(job=job))
    assert h==load(checked(CASE/'results.json',SUMMARY))['results'][1]['sha']
    proofs=[h]
    for a,b in ranges(len(ids)):
        db[ids[a:b]],u[ids[a:b]],h=block(folder/str(a),pin,dict(start=a,end=b))
        proofs.append(h)
    info,g,fid,jobs=sites()
    finder,y,tol=nav(info,g,fid)
    links=((i,j,[(db[int(k)],d) for k,d in parts]) for (i,j),parts in cells.items()
           if not any(u[int(k)] for k,d in parts))
    net=Network(p,links,lambda a,b:legal(finder,p[a],p[b],y,tol))
    base=cfg['line']
    result=net.solve(base[0],base[-1],2.)
    data=dict(proof=proofs,plan=pin,found=bool(result),base=evaluate(p,base,tree,db,u))
    if result:
        line,cost=result
        alt=evaluate(p,line,tree,db,u)
        assert alt['high']<=2+1.e-9 and not alt['uncertain'] and abs(cost-alt['cost'])<1.e-7
        data['alt']=alt
        print({k:v for k,v in alt.items() if k!='line'})
    write(folder/'results.json',data)
    print(bool(result),digest(folder/'results.json'))


if __name__=='__main__':
    {'prepare':prepare,'run':run,'check':check}[sys.argv[1]](Path(sys.argv[2]))
