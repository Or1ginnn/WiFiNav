"""Matched radio replays and per-process batching, with the run01 solver frozen."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import os
import subprocess
import sys
import time

import numpy as np
import wifinav_grid2 as radio
from wifinav_grid2 import checked, digest, load, write, require, PARENT

RUN = PARENT/'run01'
FIELD = 'HY1NcmCgn3n.L1'
STARTS = [45056,9216,63488]  # by physical card index, frozen before timing
MODES = {'old':0,'pair':240_000_000,'compact':160_000_000}
PIN = 'afafa01bd64b72589460a19223ba2312777882fa4ebcd1f6fac9634bf57c0f7e'
GRID = '1287f33bd41d08529c8e2ecedeb1ab6b7667ed0791bef17730db34794db6a958'
SOLVE = radio.compute


def tuned(spec, mode):
    rays, depth, n = spec
    if not rays or mode=='old':
        return spec
    # Bound deterministic scratch lanes. Keep each receiver's original
    # duplicate-filter slice, all launch directions and the original path cap.
    return rays,depth,max(n,min(16,2*n,MODES[mode]//(rays*depth)))


@contextmanager
def grouping(mode, trace=None):
    import wifinav_ray_convergence as cv
    original = cv.collect
    def collect(world,g,fid,xyz,spec,calls):
        result = original(world,g,fid,xyz,tuned(spec,mode),calls)
        if trace is not None:
            # Hash the actual ordered physical paths per receiver before pooling.
            trace.update(repr((spec,xyz.tolist(),result)).encode())
        return result
    cv.collect = collect
    try:
        yield
    finally:
        cv.collect = original


def compare(a,b):
    require(set(a)==set(b),'keys')
    changed = {}
    for k,v in a.items():
        x = b[k]
        require(v.shape==x.shape and v.dtype==x.dtype,'shape/type '+k)
        changed[k] = int(np.sum((v!=x)&~(np.isnan(v)&np.isnan(x))))
    x,y = a['clean'],b['clean']
    return dict(changed=changed,max_db=float(np.max(np.abs(x-y))),
                flips={str(t):int(np.sum((x<t)!=(y<t))) for t in (-67,-75)})


def original(i):
    cfg = load(checked(RUN/'config.json',PIN))
    prefix = str(radio.block_path(RUN/'val',FIELD,STARTS[i]))
    marker = Path(prefix+'.json')
    m = load(marker)
    require((m['key'],m['start'],m['stop'],m['gpu'],m['grid'])==
            (FIELD,STARTS[i],STARTS[i]+1024,cfg['devices'][i],GRID),'checkpoint')
    with np.load(checked(Path(prefix+'.npz'),m['sha'])) as z:
        data = dict(z)
    counts = radio.validate(data,1024)
    require(all(m[k]==v for k,v in counts.items()),'metadata')
    return data,m,digest(marker)


def replay(out,mode,i):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    baseline,m,pin = original(i)
    require(m['gpu']==os.environ['CUDA_VISIBLE_DEVICES'],'device')
    folder = RUN/'val'
    rec = load(checked(folder/'grid.json',GRID))['floors'][FIELD]
    g = load(checked(radio.ROOT/rec['geometry'],rec['sha']))
    xyz = np.load(checked(folder/'grids'/(FIELD+'.npy'),rec['grid']))[m['start']:m['stop']]
    with TemporaryDirectory(dir=out) as tmp:
        world,structure = make_scene(g,Path(tmp))
        fid = FIELD.split('.')[1]
        trace = sha256()
        with grouping(mode):
            SOLVE(world,g,fid,xyz[baseline['hard'][:16]])
        print('warm',mode,i,flush=True)
        begin = time.monotonic()
        with grouping(mode,trace):
            arrays,stats = SOLVE(world,g,fid,xyz)
        counts = radio.validate(arrays,len(xyz))
        name = f'{mode}-{i}'
        path = out/(name+'.npz')
        sha = radio.archive(path,**arrays)
        elapsed = time.monotonic()-begin
        result = dict(mode=mode,card=i,marker=pin,gpu=m['gpu'],start=m['start'],
                      sha=sha,trace=trace.hexdigest(),seconds=elapsed,
                      comparison=compare(baseline,arrays),**stats,**counts)
        write(out/(name+'.json'),result)
        print(result,flush=True)


def launch(devices,out,argv):
    children = []
    try:
        for i,uid in enumerate(devices):
            env = dict(os.environ,CUDA_VISIBLE_DEVICES=uid,WIFINAV_RAY_VARIANT='cuda_ad_mono_polarized',
                       LD_PRELOAD='/usr/lib/x86_64-linux-gnu/libstdc++.so.6')
            with (out/(uid+'.log')).open('x') as stream:
                child = subprocess.Popen([str(radio.RAY),'-u','-B',__file__,*argv,str(i)],
                    env=env,stdout=stream,stderr=subprocess.STDOUT)
            children.append(child)
            write(out/'pids.json',dict(zip(devices,[p.pid for p in children])))
        while True:
            codes = [p.poll() for p in children]
            require(all(v in (0,None) for v in codes),str(codes))
            if all(v==0 for v in codes):
                return
            time.sleep(2)
    finally:
        for p in children:
            if p.poll() is None:
                p.terminate()
        for p in children:
            p.wait()


def assess(out,mode):
    rows = []
    for i in range(3):
        data,m,pin = original(i)
        pair = []
        for label in ('old',mode):
            name = f'{label}-{i}'
            r = load(out/(name+'.json'))
            require((r['mode'],r['marker'],r['card'],r['gpu'])==(label,pin,i,m['gpu']),'order')
            with np.load(checked(out/(name+'.npz'),r['sha'])) as z:
                a = dict(z)
            require(all(r[k]==v for k,v in radio.validate(a,1024).items()),'stats')
            diff = compare(data,a)
            require(diff==r['comparison'] and not any(diff['changed'].values()),'numerical drift '+name)
            pair.append(r)
        old,new = pair
        require(old['trace']==new['trace'],'paths changed')
        rows.append(dict(start=m['start'],old=old['seconds'],new=new['seconds'],
                    trace=new['trace'],gpu=m['gpu'],n=m['n'],hard=m['hard'],extra=m['extra'],
                    old_calls=old['repair_calls'],new_calls=new['repair_calls']))
    factor = sum(r['old'] for r in rows)/sum(r['new'] for r in rows)
    require(factor>=1.05 and all(r['new']<r['old'] for r in rows),'speed gate')
    return dict(mode=mode,rows=rows,speedup=factor,protocol=digest(out/'protocol.json'))


def benchmark(out,mode):
    import wifinav_grid2_pipeline as pipeline
    require(out.parent==PARENT and mode!='old','output')
    cfg = pipeline.check_environment()
    out.mkdir()
    write(out/'protocol.json',dict(commit=radio.commit(),script=digest(Path(__file__)),
          config=PIN,grid=GRID,mode=mode,lanes=MODES[mode],threshold=1.05,
          markers=[original(i)[2] for i in range(3)],devices=cfg['devices']))
    for label in ('old',mode):
        require(radio.inspect_cards([0,1,2])==cfg['devices'],'cards')
        dest = out/label
        dest.mkdir()
        launch(cfg['devices'],dest,['replay',str(out),label])
    result = assess(out,mode)
    write(out/'accepted.json',result)
    print(result,flush=True)


if __name__=='__main__':
    require(__debug__,'enable assertions')
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=['bench','replay'])
    cli.add_argument('out',type=Path)
    cli.add_argument('mode',choices=list(MODES))
    cli.add_argument('index',type=int,nargs='?')
    args = cli.parse_args()
    if args.action=='bench':
        benchmark(args.out.resolve(),args.mode)
    else:
        replay(args.out.resolve(),args.mode,args.index)
