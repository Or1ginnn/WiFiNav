"""Isolated full-resolution Val AP trial. Never change official geometry or release files."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import numpy as np

from wifinav_position import BASE,ROOT,sources,SPEC,PIN
from wifinav_grid2 import checked,digest,load,write,commit,archive,ranges,compute,validate
from wifinav_batch2 import grouping

PRE=ROOT/'runtime/diagnostics/wifinav_position_20261218'
SIGHT='831f6a8787561e556ea92a3d2ef51bebe90d83377a8d685784600b88034fbff3'
ORIGINAL='9bc047878ae7833d526e418ce0c1f5c620d7d12c8d1b097a4e4869536da03f2d'


def jobs():
    grid,_=sources()
    nominations=load(checked(PRE/'sight02/manifest.json',SIGHT))
    sites=load(checked(PRE/'sites01/sites.json',nominations['sites']))['floors']
    for k,h in nominations['files'].items():
        info=load(checked(PRE/'sight02'/(k+'.json'),h))
        assert info['key']==k and info['points']==sites[k]['points']
        j=info['priority']
        if not j:
            continue
        a,b=info['points'][0],info['points'][j]
        assert a['xyz']==grid[k]['ap'] and not b['failed'] and b['distance']>=1.29999
        yield dict(key=k,source=h,prior=a,site=b,n=grid[k]['n'],grid=grid[k]['grid'],
                   geometry=grid[k]['sha'],rows=grid[k]['rows'])


def inputs(job,grid):
    k=job['key']
    g=load(checked(ROOT/grid[k]['geometry'],job['geometry']))
    fid=k.split('.')[1]
    cfg=g['config']
    assert g['split']=='val' and cfg['ap_height_above_floor_m']==1.6 and cfg['rx_height_above_floor_m']==.6
    old,=g['floors'][fid]['candidates']
    assert old['xyz']==job['prior']['xyz']
    g['floors'][fid]['candidates']=[dict(index=job['site']['rank']-1,xyz=job['site']['xyz'])]
    xyz=np.load(checked(BASE/'grids'/(k+'.npy'),job['grid']))
    assert len(xyz)==job['n']
    return g,fid,xyz


def prepare(out):
    batch=sorted(jobs(),key=lambda v:(-v['n'],v['key']))
    assert len(batch)==len(set(v['key'] for v in batch))==25
    assert sum(len(v['rows']) for v in batch)==350 and sum(v['n'] for v in batch)==2582805
    checked(PRE/'base01/manifest.json',ORIGINAL)
    grid,_=sources()
    for job in batch:
        inputs(job,grid)
    out.mkdir()
    write(out/'plan.json',dict(commit=commit(),code=digest(Path(__file__)),original=ORIGINAL,
          source=PIN,sight=SIGHT,jobs=batch,spec=SPEC,scope='frozen 25-site comparison only',
          block=1024,grouping='pair',through='fp64 validity retry',aspiration=500))
    print(digest(out/'plan.json'),sum(len(list(ranges(t['n']))) for t in batch))


def run(out,pin,*,resolve=inputs):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_through import recover,tiny
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    spec=load(checked(out/'plan.json',pin))
    assert spec['code']==digest(Path(__file__)) and spec['commit']==commit()
    grid,_=sources()
    gpu=os.environ['CUDA_VISIBLE_DEVICES']
    initialize()
    for job in spec['jobs']:
        k=job['key']
        folder=out/k
        folder.mkdir(exist_ok=True)
        remaining=[(a,b) for a,b in ranges(job['n']) if not (folder/str(a)).exists()]
        if not remaining:
            continue
        g,fid,xyz=resolve(job,grid)
        with TemporaryDirectory(dir=out) as tmp, grouping('pair'):
            world,structure=make_scene(g,Path(tmp))
            for a,b in remaining:
                dest=folder/str(a)
                try:
                    dest.mkdir()
                except FileExistsError:
                    continue
                start=time.monotonic()
                evidence=[]
                try:
                    with recover(evidence):
                        data,stats=compute(world,g,fid,xyz[a:b])
                    counts=validate(data,b-a)
                    assert all(tiny(t['real'],t['imag']) for t in evidence)
                except ValueError as exc:
                    write(dest/'failure.json',dict(plan=pin,gpu=gpu,key=k,start=a,end=b,error=str(exc)))
                    print('FAIL',k,a,b,repr(exc),flush=True)
                    continue
                sha=archive(dest/'rx.npz',**data)
                duration=time.monotonic()-start
                write(dest/'done.json',dict(plan=pin,key=k,start=a,end=b,gpu=gpu,seconds=duration,
                      sha=sha,counts=counts,stats=stats,records=evidence))
                print(k,a,b,counts['uncertain'],len(evidence),round(duration,2),flush=True)
            del world,structure
    print('done',gpu,flush=True)


if __name__=='__main__':
    {'prepare':prepare,'run':run}[sys.argv[1]](Path(sys.argv[2]),*sys.argv[3:])
