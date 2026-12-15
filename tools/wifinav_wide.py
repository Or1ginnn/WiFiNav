"""Paired 4090 trials of larger receiver groups, independent of run01 outputs."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import time

import numpy as np
import wifinav_batch2 as base
from wifinav_batch2 import RUN, PARENT, FIELD, PIN, GRID, radio, checked, load, digest, write, require

# Original three 1024-point blocks, plus three aligned 128-point slices.
# The extra slices include both observed ambiguous classifications.
EXTRA = ((124928,896),(111616,768),(102400,832))
LIMITS = {'wide':360000000, 'medium':300000000}
PRIOR = 'c219e799227df0efea44b46c7d82c0da6d886e4024e0bd5170eb3e74e16b23c9'
REFERENCE = base.tuned


def tune(spec,mode):
    r,d,n = spec
    if mode=='pair' or not r:
        return REFERENCE(spec,mode)
    return r,d,max(n,min(16,LIMITS[mode]//(r*d)))


@contextmanager
def group(mode,trace=None):
    # Only in this dedicated process. Reuse the exact same path tracing hook.
    old = base.tuned
    try:
        base.tuned = tune
        with base.grouping(mode,trace):
            yield
    finally:
        base.tuned = old


def subset(z,i,count):
    j = i+count
    hard = z['hard']
    pick = (hard>=i)&(hard<j)
    out = {k:z[k][i:j] for k in ('clean','primary','uncertain')}
    out.update({k:z[k][pick] for k in ('echoes','powers','retry')})
    out['hard'] = hard[pick]-i
    radio.validate(out,count)
    return out


def inputs(i,extra):
    if not extra:
        z,m,pin = base.original(i)
        return z,m['start'],pin
    start,offset = EXTRA[i]
    p = str(radio.block_path(RUN/'val',FIELD,start))
    path = Path(p+'.json')
    m = load(path)
    cfg = load(checked(RUN/'config.json',PIN))
    require(m['switch_sha']==PRIOR and m['grid']==GRID and m['gpu']==cfg['devices'][i]
            and m['key']==FIELD and m['start']==start and m['stop']==start+1024,'extra input')
    with np.load(checked(Path(p+'.npz'),m['sha'])) as data:
        z = subset(data,offset,128)
    require(z['uncertain'].sum()==int(i!=0),'coverage')
    return z,start+offset,digest(path)


def replay(root,mode,i):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    folder = RUN/'val'
    rec = load(checked(folder/'grid.json',GRID))['floors'][FIELD]
    g = load(checked(radio.ROOT/rec['geometry'],rec['sha']))
    xyz = np.load(checked(folder/'grids'/(FIELD+'.npy'),rec['grid']))
    gpu = os.environ['CUDA_VISIBLE_DEVICES']
    require(gpu==load(checked(RUN/'config.json',PIN))['devices'][i],'card')
    with TemporaryDirectory(dir=root) as tmp:
        world,structure = make_scene(g,Path(tmp))
        fid = FIELD.split('.')[1]
        for extra in (0,1):
            ref,start,pin = inputs(i,extra)
            points = xyz[start:start+len(ref['clean'])]
            if not extra:
                with group(mode):
                    base.SOLVE(world,g,fid,points[ref['hard'][:16]])
                print('warm',mode,i,flush=True)
            trace = sha256()
            begin = time.monotonic()
            with group(mode,trace):
                data,stats = base.SOLVE(world,g,fid,points)
            counts = radio.validate(data,len(points))
            name = f'{mode}-{i}-{extra}'
            sha = radio.archive(root/(name+'.npz'),**data)
            seconds = time.monotonic()-begin
            result = dict(mode=mode,index=i,gpu=gpu,marker=pin,start=start,sha=sha,
                          seconds=seconds,trace=trace.hexdigest(),diff=base.compare(ref,data),
                          **counts,**stats)
            write(root/(name+'.json'),result)
            print(name,seconds,counts,result['diff'],flush=True)


def launch(script,devices,dest,args):
    children = []
    try:
        for i,uid in enumerate(devices):
            env = dict(os.environ,CUDA_VISIBLE_DEVICES=uid,WIFINAV_RAY_VARIANT='cuda_ad_mono_polarized',
                       LD_PRELOAD='/usr/lib/x86_64-linux-gnu/libstdc++.so.6')
            with (dest/(uid+'.log')).open('x') as log:
                child = subprocess.Popen([str(radio.RAY),'-B','-u',str(script),*args,str(i)],
                    env=env,stdout=log,stderr=subprocess.STDOUT)
            children.append(child)
            write(dest/'pids.json',dict(zip(devices,[p.pid for p in children])))
        while True:
            status = [p.poll() for p in children]
            require(all(x in (0,None) for x in status),'worker failure '+str(status))
            if all(x==0 for x in status):
                break
            time.sleep(2)
    finally:
        for p in children:
            if p.poll() is None:
                p.terminate()
        for p in children:
            p.wait()


def decision(rows):
    main = [r for r in rows if not r['extra_slice']]
    require(len(main)==3 and len(rows)==6,'six paired trials')
    ratio = sum(r['before'] for r in main)/sum(r['after'] for r in main)
    return dict(speedup=ratio,passed=ratio>=1.05 and all(r['before']>r['after'] for r in main))


def assess(root):
    proto = load(root/'protocol.json')
    cfg = load(checked(RUN/'config.json',PIN))
    require(proto['code']==digest(Path(__file__)) and proto['baseline']==digest(Path(base.__file__))
            and proto['candidate'] in LIMITS and proto['threshold']==1.05 and
            proto['prior']==digest(RUN/'batch_switch.json')==PRIOR,'protocol drift')
    rows = []
    for extra in (0,1):
        for i in range(3):
            ref,start,pin = inputs(i,extra)
            pair = []
            for mode in ('pair',proto['candidate']):
                name = f'{mode}-{i}-{extra}'
                r = load(root/(name+'.json'))
                require(r['mode']==mode and r['gpu']==cfg['devices'][i] and r['start']==start and
                        r['marker']==pin==proto['markers'][extra][i] and r['seconds']>0,name)
                with np.load(checked(root/(name+'.npz'),r['sha'])) as z:
                    arrays = dict(z)
                require(all(r[k]==v for k,v in radio.validate(arrays,len(ref['clean'])).items()),'counts')
                diff = base.compare(ref,arrays)
                require(diff==r['diff'] and not any(diff['changed'].values()),'drift '+name)
                pair.append(r)
            a,b = pair
            require(a['trace']==b['trace'],'path change '+name)
            rows.append(dict(start=start,n=a['n'],hard=a['hard'],extra_slice=extra,
                             uncertain=a['uncertain'],before=a['seconds'],after=b['seconds'],
                             calls=[a['repair_calls'],b['repair_calls']],trace=a['trace']))
    return dict(rows=rows,protocol=digest(root/'protocol.json'),mode=proto['candidate'],**decision(rows))


def benchmark(root,mode):
    import wifinav_grid2_pipeline as pipeline
    require(root.parent==PARENT and mode in LIMITS,'fresh benchmark')
    cfg = pipeline.check_environment()
    root.mkdir()
    write(root/'protocol.json',dict(commit=radio.commit(),candidate=mode,lanes=LIMITS[mode],
          threshold=1.05,code=digest(Path(__file__)),baseline=digest(Path(base.__file__)),
          markers=[[inputs(i,j)[2] for i in range(3)] for j in (0,1)],prior=PRIOR,
          config=PIN,grid=GRID,devices=cfg['devices']))
    for label in ('pair',mode):
        require(radio.inspect_cards([0,1,2])==cfg['devices'],'busy')
        dest=root/label
        dest.mkdir()
        launch(__file__,cfg['devices'],dest,['replay',str(root),label])
    result = assess(root)
    write(root/'report.json',result)
    print('passed',result['passed'],'factor',result['speedup'],flush=True)


if __name__=='__main__':
    require(__debug__,'assertions required')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=('bench','replay'))
    cli.add_argument('root',type=Path)
    cli.add_argument('mode',choices=['pair',*LIMITS])
    cli.add_argument('index',type=int,nargs='?')
    a=cli.parse_args()
    if a.action=='bench':
        benchmark(a.root.resolve(),a.mode)
    else:
        replay(a.root.resolve(),a.mode,a.index)
