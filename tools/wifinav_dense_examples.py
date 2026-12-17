"""Matched 2 cm on-path signal checks for every other previous HTML example."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import time
import numpy as np
from wifinav_dense_radio import FIRST, PIN, inputs
from wifinav_dense_paths import REPORT
from wifinav_grid2 import archive, checked, commit, compute, digest, load, validate, write
from wifinav_batch2 import grouping

NAV='d199ae1e8746b57214374f95c8252fcdca922bd3d582ea27694e3cfedf7e2c14'


def files(root):
    m=load(checked(root/'nav/manifest.json',NAV))
    assert (m['source'],m['report'])==(PIN,REPORT)
    return m['files']


def read(root,key):
    folder=root/'nav'/key
    cfg=load(checked(folder/'paths.json',files(root)[key]))
    with np.load(checked(folder/'nav.npz',cfg['sha'])) as z:
        return cfg,dict(z)


def prepare(root):
    out=root/'examples'
    out.mkdir()
    jobs=[]
    for key in files(root):
        if key==FIRST:
            continue
        cfg,_=read(root,key)
        for j in cfg['jobs']:
            n=cfg['review'][str(j['j'])]
            jobs.append(dict(job=j,pair=n,n=len(cfg['paths'][str(n)]['rx'])))
    assert len(jobs)==24
    write(out/'plan.json',dict(nav=NAV,commit=commit(),jobs=jobs,code=digest(Path(__file__))))
    print(digest(out/'plan.json'),sum(q['n'] for q in jobs))


def run(root):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    out=root/'examples'
    plan=load(out/'plan.json')
    assert plan['nav']==NAV and digest(Path(__file__))==plan['code']
    with TemporaryDirectory(dir=out) as tmp, grouping('pair'):
        current=None
        for i,rec in enumerate(plan['jobs']):
            folder=out/str(i)
            try:
                folder.mkdir()
            except FileExistsError:
                continue
            start=time.monotonic()
            job=rec['job']
            key=job['key']
            if current!=key:
                if current is not None:
                    del world,structure
                cfg,z=read(root,key)
                info,g,fid,jobs=inputs(key)
                world,structure=make_scene(g,Path(tmp))
                current=key
            assert job in jobs
            g['floors'][fid]['candidates']=[job['site']]
            ix=cfg['paths'][str(rec['pair'])]['rx']
            arrays,stats=compute(world,g,fid,z['xyz'][ix])
            counts=validate(arrays,rec['n'])
            sha=archive(folder/'rx.npz',**arrays)
            elapsed=time.monotonic()-start
            write(folder/'done.json',dict(plan=digest(out/'plan.json'),sha=sha,record=rec,
                  counts=counts,stats=stats,gpu=os.environ['CUDA_VISIBLE_DEVICES'],seconds=elapsed))
            print(i,key,rec['pair'],job['j'],counts,round(elapsed,2),flush=True)


if __name__=='__main__':
    {'run':run,'prepare':prepare}[sys.argv[1]](Path(sys.argv[2]))
