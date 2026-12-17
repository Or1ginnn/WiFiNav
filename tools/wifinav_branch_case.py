"""Recheck the single apparent new channel on the fine unblocked graph."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
from scipy.spatial import cKDTree
from wifinav_branch_dense import BATCH,SRC,compute,validate,archive,load,checked,commit,digest,inputs,write,grouping
from wifinav_dense_examples import read,NAV
from wifinav_dense_paths import shortest,nav
from wifinav_spatial import pieces

KEY='QN2dRqwd84J.L1'
PIN='7a44559be9f2fcdbe1f71a4e65b12da7fbb18187667d6cbec5c0ddd21ea56cb6'


def sites():
    plan=load(checked(BATCH.parent/'structure01/fresh/plan.json',PIN))
    info,g,fid,jobs=inputs(KEY)
    new,=[r for r in plan['jobs'] if r['key']==KEY]
    assert new['site']['index']==225 and jobs[0]['j']==0
    return info,g,fid,[jobs[0],new]


def prepare(folder):
    from scipy.sparse import csr_matrix
    from wifinav_v2_routes import legal
    from wifinav_retest_radio import read as original
    from wifinav_site import part
    folder.mkdir()
    info,g,fid,jobs=sites()
    finder,y,tol=nav(info,g,fid)
    _,raw=original(BATCH/'geo',KEY)
    _,z=read(SRC,KEY)
    p,e=z['p'],z['ij']
    valid=np.flatnonzero(np.isfinite(p).all(axis=1))
    ends=part(raw,info['probes'][91][0])[0][[0,-1]]
    err,ix=cKDTree(p[valid,::2]).query(ends)
    assert err.max()<1.e-6
    s,t=map(int,valid[ix])
    a=csr_matrix((np.linalg.norm(p[e[:,0]]-p[e[:,1]],axis=1),tuple(e.T)),shape=(len(p),)*2)
    line=shortest(a+a.T,s,t,lambda i,j:legal(finder,p[i],p[j],y,tol))
    _,ix,d=pieces(p[line],cKDTree(z['xyz'][:,::2]))
    cfg=dict(commit=commit(),nav=NAV,plan=PIN,key=KEY,pair=92,line=line,length=float(d.sum()),
             ids=np.unique(ix).tolist(),jobs=jobs)
    write(folder/'plan.json',cfg)
    print(cfg['length'],len(cfg['ids']),digest(folder/'plan.json'))


def run(folder):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    _,g,fid,jobs=sites()
    cfg=load(folder/'plan.json')
    assert cfg['jobs']==jobs and cfg['commit']==commit()
    _,z=read(SRC,KEY)
    xyz=z['xyz'][cfg['ids']]
    with TemporaryDirectory(dir=folder) as tmp,grouping('pair'):
        world,structure=make_scene(g,Path(tmp))
        for job in jobs:
            sub=folder/str(job['j'])
            sub.mkdir()
            g['floors'][fid]['candidates']=[job['site']]
            data,stats=compute(world,g,fid,xyz)
            write(sub/'done.json',dict(stats=stats,job=job,counts=validate(data,len(xyz)),
                sha=archive(sub/'rx.npz',**data),plan=digest(folder/'plan.json')))


def check(folder):
    from wifinav_dense_check import block,measure
    _,z=read(SRC,KEY)
    cfg=load(folder/'plan.json')
    pin=digest(folder/'plan.json')
    results=[]
    for job in sites()[-1]:
        db=np.full(len(z['xyz']),np.nan)
        u=np.ones(len(db),bool)
        db[cfg['ids']],u[cfg['ids']],h=block(folder/str(job['j']),pin,dict(job=job))
        a=measure(z['p'],cfg['line'],cKDTree(z['xyz'][:,::2]),db,u)
        a.pop('line')
        results.append(dict(job=job,sha=h,metrics=a))
    write(folder/'results.json',dict(results=results,plan=pin))
    print(results,digest(folder/'results.json'))


if __name__=='__main__':
    {'prepare':prepare,'run':run,'check':check}[sys.argv[1]](Path(sys.argv[2]))
