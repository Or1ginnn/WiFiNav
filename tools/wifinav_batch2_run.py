"""Resume the existing validation-first pipeline with a certified batch layout."""
import argparse
import fcntl
import os
from pathlib import Path
import subprocess
import time
import traceback

import wifinav_batch2 as experiment
from wifinav_batch2 import RUN, PARENT, radio, checked, load, digest, require, write


def acceptance(receipt, pin):
    require(receipt.parent.parent==PARENT and receipt.name=='accepted.json','experiment location')
    result = load(checked(receipt,pin))
    protocol = load(checked(receipt.parent/'protocol.json',result['protocol']))
    require(protocol['script']==digest(Path(experiment.__file__)) and
            protocol['mode']==result['mode']!='old' and protocol['config']==experiment.PIN and
            protocol['grid']==experiment.GRID and protocol['threshold']==1.05,'wrong test')
    require(experiment.assess(receipt.parent,result['mode'])==result,'failed replay')
    return result['mode']


def worker(folder,grid,proof):
    descriptor = load(checked(RUN/'batch_switch.json',proof))
    require(descriptor['runner']==digest(Path(__file__)) and
            descriptor['batch']==digest(Path(experiment.__file__)),'implementation drift')
    mode = descriptor['mode']

    def compute(*args):
        with experiment.grouping(mode):
            arrays,stats = experiment.SOLVE(*args)
        stats.update(batch_mode=mode,switch_sha=proof)
        return arrays,stats

    radio.compute = compute
    radio.worker(folder,grid)


def launch(folder,devices,grid,attempt,proof):
    children = []
    try:
        for device in devices:
            env = dict(os.environ,CUDA_VISIBLE_DEVICES=device,WIFINAV_RAY_VARIANT='cuda_ad_mono_polarized',
                       LD_PRELOAD='/usr/lib/x86_64-linux-gnu/libstdc++.so.6')
            with (attempt/(device+'.log')).open('x') as stream:
                child = subprocess.Popen([str(radio.RAY),'-u','-B',__file__,'worker',str(folder),grid,proof],
                                         env=env,stdout=stream,stderr=subprocess.STDOUT)
            children.append(child)
            write(attempt/'pids.json',dict(zip(devices,[p.pid for p in children])))
        while True:
            codes = [p.poll() for p in children]
            require(all(code in (0,None) for code in codes),str(codes))
            if all(code==0 for code in codes):
                break
            time.sleep(3)
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            child.wait()


def validate_marks(folder,legacy,proof):
    for name,sha in legacy.items():
        checked(folder/'blocks'/name,sha)
    for marker in (folder/'blocks').glob('*.json'):
        if marker.name not in legacy:
            require(load(marker).get('switch_sha')==proof,'unattributed '+str(marker))


def resume(receipt, pin):
    import wifinav_grid2_pipeline as production
    mode = acceptance(receipt,pin)
    cfg = production.check_environment()
    schedule = load(RUN/'pipeline.json')
    checked(Path(production.__file__),schedule['driver'])
    checked(Path(production.nav.__file__),schedule['nav'])
    path = RUN/'batch_switch.json'
    val = RUN/'val'
    if path.exists():
        desc = load(path)
        legacy = desc['legacy']
        commit = desc['commit']
    else:
        require(not (RUN/'train').exists() and not (val/'manifest.json').exists(),'expected Val radio')
        floors = load(checked(val/'grid.json',experiment.GRID))['floors']
        legacy = production.verify_blocks(val,floors,experiment.GRID)
        commit = radio.commit()
    proof = production.pinned(path,dict(commit=commit,mode=mode,legacy=legacy,
        runner=digest(Path(__file__)),batch=digest(Path(experiment.__file__)),config=experiment.PIN,
        pipeline=digest(RUN/'pipeline.json'),receipt=str(receipt.relative_to(PARENT)),sha=pin))
    print('batch switch',proof,'old blocks',len(legacy),'mode',mode,flush=True)

    def supervised(folder,devices,grid,attempt):
        require(devices==cfg['devices'],'cards')
        previous = legacy if folder==val else {}
        validate_marks(folder,previous,proof)
        launch(folder,devices,grid,attempt,proof)
        validate_marks(folder,previous,proof)
        checked(path,proof)

    radio.supervise = supervised
    production.pipeline()


if __name__=='__main__':
    require(__debug__,'assertions required')
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=['resume','worker'])
    cli.add_argument('path',type=Path)
    cli.add_argument('sha')
    cli.add_argument('proof',nargs='?')
    args = cli.parse_args()
    if args.action=='worker':
        worker(args.path.resolve(),args.sha,args.proof)
    else:
        with (RUN/'run.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                resume(args.path.resolve(),args.sha)
            except BaseException:
                log = RUN/f'failure_batch_{os.getpid()}.log'
                log.write_text(traceback.format_exc())
                import wifinav_grid2_pipeline as production
                prev = load(RUN/'status.json')
                production.state(prev['split'],'halted',failure=log.name,previous=prev['stage'])
                raise
