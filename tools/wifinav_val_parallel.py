"""Additional workers for the tail of the locked run05 validation queue only."""
import ctypes
import fcntl
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed

import wifinav_route_cuda as driver
from wifinav_route_cuda import (ROOT, RUN, PARENT, FOLDER, RADIO, checked, load,
    digest, require, write, check_environment, radio, verify_assets)

OUT = RUN/'val'
DEST = OUT/FOLDER
SCRATCH = PARENT/'parallel05'
LOG = PARENT/'run05.log'
METHOD = '7031ca23c907bc2708a3577889e95cf1f9c8cee6d89c7a4c71f167f05e631e58'
COUNT = 36


def controller(pid):
    state = load(RUN/'status.json')
    require((state['pid'],state['split'],state['stage'],state.get('folder')) ==
            (pid,'val','routes',FOLDER), 'controller changed')
    root = Path('/proc')/str(pid)
    require(root.stat().st_uid == os.getuid() and (root/'cwd').resolve()==ROOT and
            (root/'fd/1').resolve()==LOG and
            b'tools/wifinav_route_cuda.py' in (root/'cmdline').read_bytes(), 'owner')
    for fd in (8,9):
        require('FLOCK' in (root/f'fdinfo/{fd}').read_text(),'project lock')
    require(not (OUT/'STOP').exists() and not (RUN/'train').exists(),'paused')


def ahead(order, index, log):
    # Do not publish near the moving queue head or after any failure.
    if 'failure' in log or 'Traceback' in log:
        return False
    started = {line.split()[1] for line in log.splitlines()
               if line.startswith('start ') and len(line.split())>=3}
    return bool(started) and started.issubset(order[:max(0,index-8)])


def move_new(source, dest):
    # Linux renameat2(RENAME_NOREPLACE). Never replace another worker's result.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renameat2(-100,os.fsencode(source),-100,os.fsencode(dest),1):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(dest))


def available(pid,order,i):
    controller(pid)
    return (ahead(order,i,LOG.read_text()) and
            not any(DEST.glob(order[i]+'.*')))


def run():
    cfg = check_environment()
    method = load(checked(DEST/'method.json',METHOD))
    require(method['assets']==verify_assets() and cfg['devices']==method['devices'],'assets')
    pid = load(RUN/'status.json')['pid']
    controller(pid)
    apps = subprocess.check_output(['nvidia-smi','--query-compute-apps=gpu_uuid,pid',
                                    '--format=csv,noheader'],text=True)
    seen = set()
    for line in apps.splitlines():
        gpu,proc = map(str.strip,line.split(','))
        if gpu in cfg['devices']:
            require(int((Path('/proc')/proc/'stat').read_text().split()[3])==pid,'shared GPU')
            seen.add(gpu)
    require(seen==set(cfg['devices']),'original workers missing')
    data = load(checked(OUT/'manifest.json',RADIO))
    floors = load(checked(OUT/'grid.json',data['grid']))['floors']
    order = sorted(floors,key=lambda k:-floors[k]['n'])
    ctx = dict(protocol=method['prior'],radio=RADIO,grid=data['grid'],method=METHOD)
    checked(RUN/'pipeline.json',method['prior'])
    indices = [i for i in range(len(order)-COUNT,len(order)) if available(pid,order,i)]
    require(indices and len(order)==75,'no safe jobs')
    scratch = SCRATCH/'work'
    scratch.mkdir()
    write(SCRATCH/'schedule.json',dict(pid=pid,method=METHOD,controller_workers=8,
          workers=len(indices),commit=radio.commit(),script=digest(Path(__file__)),
          floors=[order[i] for i in indices]))
    with ProcessPoolExecutor(len(indices),initializer=driver.init_worker,
            initargs=(cfg['devices'],method['assets']),mp_context=mp.get_context('spawn')) as pool:
        futures = {}
        for i in indices:
            k = order[i]
            args = ('val',k,floors[k],OUT,data['files'][k]['sha'],scratch,ctx)
            futures[pool.submit(driver.job,args)] = i
        for f in as_completed(futures):
            i = futures[f]
            k,sha = f.result()
            require(k==order[i] and load(scratch/(k+'.done'))['sha']==sha,'wrong marker')
            doc = load(checked(scratch/(k+'.json'),sha))
            checked(scratch/(k+'.npz'),doc['graph'])
            require(doc['context']==ctx and [r['row'] for r in doc['rows']]==floors[k]['rows'],'rows')
            if not available(pid,order,i):
                print('held back',k,flush=True)
                continue
            # Same job and method as main. The controller rechecks the marker,
            # both file hashes and source rows, then independently audits paths.
            for suffix in ('.npz','.json','.done'):
                move_new(scratch/(k+suffix),DEST/(k+suffix))
            print('published',k,len(doc['rows']),sha,flush=True)


if __name__=='__main__':
    require(__debug__ and Path.cwd()==ROOT,'project root and checks required')
    SCRATCH.mkdir(exist_ok=True)
    with (SCRATCH/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run()
