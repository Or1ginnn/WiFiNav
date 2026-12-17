"""Frozen Train site review. Same physical solver and receiver grid as grid2."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import numpy as np

from wifinav_grid2 import (ROOT, STEP, archive, checked, commit, compute, coordinates,
                           digest, load, ranges, validate, write)
from wifinav_batch2 import grouping

SOURCE = ROOT/'runtime/diagnostics/wifinav_site_20261217'
PIN = '7eb0696a1932e4eff813afbf993528cf575cc2a61959cdaa4ad932b720ef8caf'
FIRST = 'GPyDUnjwZQy.L3'


def inputs(key):
    plan = load(checked(SOURCE/'fresh/plan.json', PIN))
    geo = load(checked(SOURCE/'geo/manifest.json', plan['geo']))
    info = load(checked(SOURCE/'geo'/(key+'.json'), geo['files'][key]))
    g = load(checked(ROOT/info['geometry'], info['sha']))
    fid = key.split('.')[1]
    assert g['split']=='train' and STEP==.02 and info['key']==key
    return info,g,fid,[j for j in plan['jobs'] if j['key']==key]


def prepare(out):
    info,g,fid,jobs = inputs(FIRST)
    assert [j['j'] for j in jobs]==[0,3,8,4]
    xyz = coordinates(dict(info,y=g['floors'][fid]['y']))
    with np.load(checked(SOURCE/'geo'/(FIRST+'.npz'),info['archive'])) as z:
        assert np.max(abs(z['ground']-xyz[:,::2]))<1.e-7
    out.mkdir()
    sha = archive(out/'grid.npz',xyz=xyz)
    write(out/'plan.json',dict(commit=commit(),code=digest(Path(__file__)),source=PIN,
          key=FIRST,jobs=jobs,grid=sha,step=STEP,n=len(xyz),mode='pair',
          threshold=-75,cap=2,recovery=.05))
    print(digest(out/'plan.json'),len(xyz))


def run(out):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    cfg=load(out/'plan.json')
    info,g,fid,jobs=inputs(FIRST)
    assert cfg['source']==PIN and jobs==cfg['jobs'] and cfg['code']==digest(Path(__file__))
    xyz=np.load(checked(out/'grid.npz',cfg['grid']))['xyz']
    pin=digest(out/'plan.json')
    with TemporaryDirectory(dir=out) as tmp, grouping('pair'):
        world,structure=make_scene(g,Path(tmp))
        for job in sorted(jobs,key=lambda j:j['j']!=3):
            g['floors'][fid]['candidates']=[job['site']]
            for a,b in ranges(len(xyz)):
                folder=out/f"ap{job['j']:02}_{a:06}"
                try:
                    folder.mkdir()
                except FileExistsError:
                    continue
                start=time.monotonic()
                arrays,stats=compute(world,g,fid,xyz[a:b])
                counts=validate(arrays,b-a)
                sha=archive(folder/'rx.npz',**arrays)
                elapsed=time.monotonic()-start
                write(folder/'done.json',dict(plan=pin,sha=sha,job=job,start=a,end=b,counts=counts,
                      stats=stats,seconds=elapsed,gpu=os.environ['CUDA_VISIBLE_DEVICES']))
                print(folder.name,b,counts['hard'],counts['uncertain'],round(elapsed,2),flush=True)


if __name__=='__main__':
    {'prepare':prepare,'run':run}[sys.argv[1]](Path(sys.argv[2]))
