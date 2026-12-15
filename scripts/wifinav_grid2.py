"""Append-only 2 cm offline power fields, with a validation barrier and GPU work stealing."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import traceback
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from wifinav_v2_route5 import ROOT, PINS, load, digest, commit
from wifinav_val_complete import checked

INDEX = ROOT/'configs/benchmark/wifinav_v2_references.json'
PARENT = ROOT/'runtime/diagnostics/wifinav_grid2_20261215'
STEP = .02
BLOCK = 1024
ORDER = ('val','train')
EXPECTED = {'val':(36,75,1000),'train':(145,286,10000)}
RAY = ROOT/'runtime/envs/sionna_rt_2_2_0_py311/bin/python'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write(path, obj):
    tmp = path.with_suffix(path.suffix+'.part')
    tmp.write_text(json.dumps(obj,allow_nan=False,separators=(',',':')))
    os.replace(tmp,path)


def archive(path, **arrays):
    tmp = path.with_suffix('.npz.part')
    with tmp.open('wb') as f:
        np.savez_compressed(f,**arrays)
    os.replace(tmp,path)
    return digest(path)


def inventory(split):
    ref = load(INDEX)[split]
    route = ROOT/ref['root']
    m = load(checked(route/'manifest.json',ref['manifest']))
    proto = load(checked(route/'protocol.json',m['protocol']))
    base = ROOT/proto['source']
    folder,pin = PINS[split]
    require(proto['source_sha']==pin and not proto['pilot'],'wrong source')
    data = load(checked(base/folder/'manifest.json',pin))
    floors = {}
    for rec in data['scenes']:
        scene = rec['scene']
        name = data['radio_dir']+'/'+scene+'.geometry.json'
        sha = rec['files'][name]
        g = load(checked(base/name,sha))
        require(g['split']==split,scene)
        for fid,floor in g['floors'].items():
            key = scene+'.'+fid
            rows = [t['source_row'] for t in g['tasks'] if t['floor']==fid]
            ap, = floor['candidates']
            require(rows==proto['tasks'][key] and len(set(rows))==len(rows)>0,key)
            floors[key] = dict(geometry=str((base/name).relative_to(ROOT)),sha=sha,rows=rows,
                 y=floor['y'],ap=ap['xyz'],partition=rec.get('partition',split),
                 exclusion=data.get('signal_label_exclusions',{}).get(scene))
    require(set(floors)==set(m['files']) and (len(data['scenes']),len(floors),
            sum(len(x['rows']) for x in floors.values()))==EXPECTED[split],split)
    return dict(split=split,source=pin,reference=ref['manifest'],floors=floors)


def coordinates(rec):
    import habitat_sim
    from solve_objectnav_rssi_graph import navigation_mesh_path
    g = load(checked(ROOT/rec['geometry'],rec['sha']))
    finder = habitat_sim.PathFinder()
    require(finder.load_nav_mesh(str(navigation_mesh_path(g))),'navmesh')
    lower,_ = finder.get_bounds()
    view = finder.get_topdown_view(STEP,rec['y'],g['config']['floor_tolerance_m'])
    r,c = np.nonzero(view)
    require(len(r)>0,'empty floor')
    return np.column_stack((float(lower[0])+c*STEP,np.full(len(c),rec['y']),float(lower[2])+r*STEP))


def grid_job(job):
    out,key,rec = job
    xyz = coordinates(rec)
    path = out/'grids'/(key+'.npy')
    with path.open('wb') as f:
        np.save(f,xyz)
    return key,dict(n=len(xyz),grid=digest(path),**rec)


def grid(out,source):
    for name in ('grids','blocks','fields'):
        (out/name).mkdir(exist_ok=True)
    path = out/'grid.json'
    if not path.exists():
        with ProcessPoolExecutor(8) as pool:
            floors = dict(pool.map(grid_job,[(out,k,r) for k,r in source['floors'].items()]))
        write(path,dict(step=STEP,source=source['source'],floors=floors))
    data = load(path)
    require(data['step']==STEP and data['source']==source['source'] and
            set(data['floors'])==set(source['floors']),'grid changed')
    for key,rec in data['floors'].items():
        checked(out/'grids'/(key+'.npy'),rec['grid'])
        require(all(rec[k]==v for k,v in source['floors'][key].items()),key)
    return data['floors']


def ranges(n):
    # A short first checkpoint lets each worker exercise the full pipeline early.
    for start in range(0,n,BLOCK):
        stop = min(n,start+BLOCK)
        if not start and stop>256:
            yield 0,256
            start=256
        yield start,stop


def compute(world,g,fid,xyz):
    from wifinav_radio_fast import primary
    from wifinav_ray_convergence import collect, GROUPS, EXTRA, evaluate, diagnose
    from wifinav_ray_refine import EXTRA as refill
    schedule = [group+tuple((k*1000,20,2) for k in extra)
                for group,extra in zip(GROUPS,EXTRA)]
    logs = []
    first = np.asarray(primary(world,g,fid,xyz,logs))
    ix = np.flatnonzero(~np.isfinite(first[:,0]))
    p = np.empty((len(ix),3))
    n = np.empty_like(p,dtype=np.int32)
    retry = np.zeros(len(ix),bool)
    calls = []
    for start in range(0,len(ix),32):
        pts = xyz[ix[start:start+32]]
        trials = [collect(world,g,fid,pts,s,calls) for s in [(0,32,16),*sum(schedule,())]]
        rows = list(zip(*trials))
        require(len(rows)==len(pts) and all(len(v[0])==1 and not v[0][0][6] for v in rows),
                'through component missing')
        sl = slice(start,start+len(pts))
        p[sl],n[sl] = map(np.array,zip(*(evaluate(r[0],r[1:10],r[10:]) for r in rows)))
        spread,flip,seen = diagnose(p[sl],n[sl])
        retry[sl] = (spread>3)|flip|~seen
        ids = np.flatnonzero(retry[sl])
        if len(ids):
            ext = [collect(world,g,fid,pts[ids],spec,calls) for spec in sum(refill,())]
            require(all(len(v)==len(ids) for v in ext),'short retry')
            for j,v in zip(ids,zip(*ext)):
                row = rows[j]
                p[start+j],n[start+j] = evaluate(row[0],row[1:10]+v[:8],row[10:]+v[8:])
    clean = first[:,0].copy()
    clean[ix] = p[:,2]
    uncertain = np.zeros(len(xyz),bool)
    spread,flip,seen = diagnose(p,n)
    uncertain[ix] = flip|~seen
    return dict(clean=clean,primary=first,hard=ix,powers=p,echoes=n,retry=retry,
                uncertain=uncertain),dict(primary_calls=len(logs),repair_calls=len(calls))


def validate(a,size):
    first,p,n,ix = (a[k] for k in ('primary','powers','echoes','hard'))
    good = np.isfinite(first[:,0])
    require(first.shape==(size,2) and not np.isinf(first).any() and
            np.isfinite(first[:,1]).all() and np.all(first[good,1]>0),'primary')
    require(np.array_equal(ix,np.flatnonzero(~good)) and p.shape==n.shape==(len(ix),3)
            and a['retry'].shape==(len(ix),) and np.isfinite(p).all() and (n>=0).all(),'evidence')
    clean = a['clean']
    require(clean.shape==(size,) and np.isfinite(clean).all() and
            np.array_equal(clean[good],first[good,0]) and np.array_equal(clean[ix],p[:,2]),'power')
    uncertain = np.zeros(size,bool)
    uncertain[ix] = ((p.min(axis=1)<-75)&(p.max(axis=1)>=-75)) | (n[:,:2]<=0).any(axis=1)
    require(np.array_equal(a['uncertain'],uncertain),'support')
    return dict(n=size,hard=len(ix),extra=int(a['retry'].sum()),uncertain=int(uncertain.sum()),
                through=int((n[:,2]==0).sum()),spread3=int((np.ptp(p,axis=1)>3).sum()),
                severe=int((clean<-75).sum()))


def block_path(out,key,start):
    return out/'blocks'/f'{key}.{start:09d}'


def worker(out,grid_sha):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    require(mi.variant()=='cuda_ad_mono_polarized','GPU required')
    gpu = os.environ['CUDA_VISIBLE_DEVICES']
    floors = load(checked(out/'grid.json',grid_sha))['floors']
    for key,rec in sorted(floors.items(),key=lambda item:item[1]['n'],reverse=True):
        if (out/'STOP').exists():
            return
        with TemporaryDirectory(dir=out) as scratch:
            active = False
            for start,stop in ranges(rec['n']):
                prefix = str(block_path(out,key,start))
                mark = Path(prefix+'.json')
                if mark.exists():
                    continue
                with open(prefix+'.lock','a') as lock:
                    try:
                        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    if mark.exists():
                        continue
                    if (out/'STOP').exists():
                        return
                    if not active:
                        g = load(checked(ROOT/rec['geometry'],rec['sha']))
                        xyz = np.load(checked(out/'grids'/(key+'.npy'),rec['grid']),mmap_mode='r')
                        world,structure = make_scene(g,Path(scratch))
                        active = True
                    t = time.time()
                    print('start',key,start,stop,flush=True)
                    arrays,stats = compute(world,g,key.split('.')[1],xyz[start:stop])
                    counts = validate(arrays,stop-start)
                    sha = archive(Path(prefix+'.npz'),**arrays)
                    write(mark,dict(key=key,start=start,stop=stop,grid=grid_sha,sha=sha,
                         gpu=gpu,pid=os.getpid(),began=t,seconds=time.time()-t,**counts,**stats))
                    print('saved',key,start,counts,round(time.time()-t,1),flush=True)
            if active:
                del world,structure


def certify(out,key,rec,grid_sha):
    xyz = np.load(checked(out/'grids'/(key+'.npy'),rec['grid']))
    require(len(xyz)==rec['n'] and np.array_equal(xyz,coordinates(rec)),key)
    fields = {k:[] for k in ('clean','uncertain','hard','retry','powers','echoes')}
    pins,totals = {},{}
    for start,stop in ranges(len(xyz)):
        prefix = str(block_path(out,key,start))
        mark = Path(prefix+'.json')
        m = load(mark)
        require((m['key'],m['start'],m['stop'],m['grid'])==(key,start,stop,grid_sha),prefix)
        with np.load(checked(Path(prefix+'.npz'),m['sha'])) as z:
            data = dict(z)
        counts = validate(data,stop-start)
        for k,v in counts.items():
            require(m[k]==v,prefix)
            totals[k] = totals.get(k,0)+v
        for k in fields:
            fields[k].append(data[k]+start if k=='hard' else data[k])
        pins[mark.name] = digest(mark)
    arrays = {k:np.concatenate(v) for k,v in fields.items()}
    require(totals['n']==len(xyz) and len(arrays['clean'])==len(xyz),'incomplete')
    path = out/'fields'/(key+'.npz')
    sha = archive(path,xyz=xyz,**arrays)
    with np.load(path) as z:
        require(np.array_equal(z['xyz'],xyz) and
                all(np.array_equal(z[k],v) for k,v in arrays.items()),'round trip')
    return dict(sha=sha,blocks=pins,counts=totals,partition=rec['partition'],
                exclusion=rec['exclusion'],ap=rec['ap'],tasks=len(rec['rows']))


def inspect_cards(cards):
    ids = []
    for card in cards:
        cmd = ['nvidia-smi','-i',str(card),'--format=csv,noheader,nounits']
        info = subprocess.check_output(cmd+['--query-gpu=uuid,memory.used'],text=True)
        uid,used = info.strip().split(',')
        other = subprocess.check_output(cmd+['--query-compute-apps=pid'],text=True)
        require(not other.strip() and int(used)<200,'GPU busy '+str(card))
        ids.append(uid)
    require(len(set(ids))==3,'three different GPUs required')
    return ids


def supervise(out,devices,grid_sha,attempt):
    workers = []
    try:
        for gpu in devices:
            env = dict(os.environ,CUDA_VISIBLE_DEVICES=gpu,WIFINAV_RAY_VARIANT='cuda_ad_mono_polarized',
                       LD_PRELOAD='/usr/lib/x86_64-linux-gnu/libstdc++.so.6')
            with (attempt/(gpu+'.log')).open('x') as log:
                p = subprocess.Popen([str(RAY),'-u','-B',__file__,'worker',str(out),grid_sha],
                                     stdout=log,stderr=subprocess.STDOUT,env=env)
            workers.append(p)
            write(attempt/'pids.json',dict(zip(devices,[w.pid for w in workers])))
        while True:
            states = [w.poll() for w in workers]
            if any(s not in (None,0) for s in states):
                raise RuntimeError('GPU worker failed '+str(states))
            if all(s==0 for s in states):
                return
            time.sleep(5)
    finally:
        for p in workers:
            if p.poll() is None:
                p.terminate()
        for p in workers:
            p.wait()


def progress(root):
    for split in ORDER:
        out = root/split
        if not (out/'grid.json').exists():
            print(split,'no grid yet')
            continue
        floors = load(out/'grid.json')['floors']
        total = sum(r['n'] for r in floors.values())
        rows = [load(p) for p in (out/'blocks').glob('*.json')]
        done = sum(r['n'] for r in rows)
        print(split,done,total,round(100*done/total,4),'%',len(rows),'blocks',
              sum(r['hard'] for r in rows),'hard',sum(r['uncertain'] for r in rows),'uncertain')
        for gpu in sorted(set(r['gpu'] for r in rows)):
            sub = [r for r in rows if r['gpu']==gpu]
            print(gpu,len(sub),sum(r['n'] for r in sub),round(sum(r['seconds'] for r in sub),1))


def run(root):
    require(__debug__ and root.parent==PARENT,'Use a new project run directory')
    root.mkdir(parents=True,exist_ok=True)
    handle = (root/'run.lock').open('a')
    fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    config = root/'config.json'
    rev = load(config)['commit'] if config.exists() else commit()

    def check_code():
        changes = subprocess.check_output(['git','status','--porcelain','--','scripts','src',
                                           'configs/benchmark/wifinav_v2_references.json'])
        require(not changes,'working tree changed')
        subprocess.run(['git','diff','--exit-code','--quiet',rev,'HEAD','--','scripts','src',
                        'configs/benchmark/wifinav_v2_references.json'],check=True)

    check_code()
    devices = inspect_cards([0,1,2])
    sources = {s:inventory(s) for s in ORDER}
    scenes = [{k.split('.')[0] for k in src['floors']} for src in sources.values()]
    require(not scenes[0]&scenes[1],'split overlap')
    meta = dict(commit=rev,script=digest(Path(__file__)),index=digest(INDEX),devices=devices,
        step=STEP,block=BLOCK,seed=86,rays=200000,depth=12,through_depth=32,
        per_group_millions=[25,24],model=None,backend='cuda_ad_mono_polarized',sources=sources)
    if config.exists():
        require(load(config)==meta,'incompatible restart')
    else:
        write(config,meta)
    for split in ORDER:
        check_code()
        out = root/split
        out.mkdir(exist_ok=True)
        result = out/'manifest.json'
        if result.exists():
            m = load(result)
            require(m['config']==digest(config) and m['grid']==digest(out/'grid.json') and
                    set(m['files'])==set(sources[split]['floors']),'invalid previous split')
            for k,info in m['files'].items():
                checked(out/'fields'/(k+'.npz'),info['sha'])
            continue
        attempt = out/time.strftime('attempt_%Y%m%d_%H%M%S')
        attempt.mkdir()
        def state(stage):
            write(root/'status.json',dict(stage=stage,split=split,pid=os.getpid(),
                  attempt=attempt.name,time=time.time(),config=digest(config)))
            print(time.ctime(),split,stage,flush=True)
        state('grids')
        require(shutil.disk_usage(out).free>50*1024**3,'low storage')
        floors = grid(out,sources[split])
        grid_sha = digest(out/'grid.json')
        print(len(floors),'floors',sum(v['n'] for v in floors.values()),'sites',flush=True)
        require(inspect_cards([0,1,2])==devices,'device change')
        state('solving')
        supervise(out,devices,grid_sha,attempt)
        require(not (out/'STOP').exists(),'paused')
        check_code()
        state('certifying')
        files = {k:certify(out,k,v,grid_sha) for k,v in floors.items()}
        require(digest(out/'grid.json')==grid_sha and load(config)==meta,'input drift')
        write(result,dict(config=digest(config),grid=grid_sha,files=files))
        state('certified')
    write(root/'status.json',dict(stage='complete',time=time.time(),
          manifests={s:digest(root/s/'manifest.json') for s in ORDER}))


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=('run','worker','progress'))
    cli.add_argument('root',type=Path)
    cli.add_argument('grid_sha',nargs='?')
    args = cli.parse_args()
    root = args.root.resolve()
    if args.action=='worker':
        worker(root,args.grid_sha)
    elif args.action=='progress':
        progress(root)
    else:
        try:
            run(root)
        except Exception:
            if root.parent==PARENT and root.is_dir():
                (root/f'failure_{os.getpid()}.log').write_text(traceback.format_exc())
            raise
