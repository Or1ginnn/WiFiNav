"""Production handoff for an accepted wide test. Keep both preceding manifests."""
import argparse
import fcntl
from pathlib import Path
import os
import traceback

import wifinav_batch2_run as previous
import wifinav_wide as wide
from wifinav_wide import (base, radio, PARENT, RUN, GRID, PRIOR, assess, group, launch,
                           checked, digest, load, write, require)


def authorize(path,sha):
    require(path.parent.parent==PARENT and path.name=='report.json','invalid report location')
    result = load(checked(path,sha))
    require(result['passed'] and result==assess(path.parent),'acceptance gate')
    return result['mode']


def worker(dest,grid,proof,index):
    meta = load(checked(RUN/'wide_switch.json',proof))
    require(meta['runner']==digest(Path(__file__)) and meta['algorithm']==digest(Path(wide.__file__))
            and meta['base']==digest(Path(base.__file__)),'solver drift')
    require(load(RUN/'config.json')['devices'][index]==os.environ['CUDA_VISIBLE_DEVICES'],'device')
    def compute(*args):
        with group(meta['mode']):
            arrays,stats = base.SOLVE(*args)
        stats.update(batch_mode=meta['mode'],switch_sha=proof)
        return arrays,stats
    radio.compute = compute
    radio.worker(dest,grid)


def resume(path,sha):
    import wifinav_grid2_pipeline as production
    cfg = production.check_environment()
    old = load(checked(RUN/'batch_switch.json',PRIOR))
    checked(Path(previous.__file__),old['runner'])
    previous.acceptance(PARENT/old['receipt'],old['sha'])
    schedule = load(checked(RUN/'pipeline.json',old['pipeline']))
    checked(Path(production.__file__),schedule['driver'])
    checked(Path(production.nav.__file__),schedule['nav'])
    mode = authorize(path,sha)
    val = RUN/'val'
    record = RUN/'wide_switch.json'
    if not record.exists():
        require(not (RUN/'train').exists() and not (val/'manifest.json').exists(),'expected Val')
        previous.validate_marks(val,old['legacy'],PRIOR)
        floors = load(checked(val/'grid.json',GRID))['floors']
        legacy = production.verify_blocks(val,floors,GRID)
        commit = radio.commit()
    else:
        meta = load(record)
        legacy,commit = meta['legacy'],meta['commit']
    proof = production.pinned(record,dict(commit=commit,mode=mode,legacy=legacy,prior=PRIOR,
        runner=digest(Path(__file__)),algorithm=digest(Path(wide.__file__)),
        base=digest(Path(base.__file__)),report=str(path.relative_to(PARENT)),sha=sha))
    previous.validate_marks(val,legacy,proof)
    print('switch',proof,'mode',mode,'saved blocks',len(legacy),flush=True)

    def supervised(folder,devices,grid,attempt):
        require(devices==cfg['devices'],'devices')
        existing = legacy if folder==val else {}
        previous.validate_marks(folder,existing,proof)
        launch(__file__,devices,attempt,['worker',str(folder),grid,proof])
        previous.validate_marks(folder,existing,proof)
        checked(record,proof)

    radio.supervise = supervised
    production.pipeline()


if __name__=='__main__':
    require(__debug__,'assertions required')
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=['resume','worker'])
    cli.add_argument('path',type=Path)
    cli.add_argument('sha')
    cli.add_argument('proof',nargs='?')
    cli.add_argument('index',nargs='?',type=int)
    a = cli.parse_args()
    if a.action=='worker':
        worker(a.path.resolve(),a.sha,a.proof,a.index)
    else:
        with (RUN/'run.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                resume(a.path.resolve(),a.sha)
            except BaseException:
                log = RUN/f'failure_wide_{os.getpid()}.log'
                log.write_text(traceback.format_exc())
                import wifinav_grid2_pipeline as production
                prev = load(RUN/'status.json')
                production.state(prev['split'],'halted',failure=log.name,previous=prev['stage'])
                raise
