"""Recover finite, nonzero, tiny through coefficients rejected by float32 norm."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import fcntl
import os
import traceback

import numpy as np
import wifinav_batch2_run as previous
import wifinav_wide as wide
from wifinav_wide import (base, radio, RUN, FIELD, PARENT, GRID, PRIOR, launch,
                           checked, digest, load, write, require)

FIELD_SHA = '8eb079049a4ecd76b76efb47378de69948c24eb4f6dea812cd29f06885c8ccf8'
FAIL = 170932


def tiny(real, imag):
    # The GPU may flush x*x and y*y separately, even when their sum would
    # be normal. Only rescue finite nonzero coefficients for which *both*
    # squares can underflow. Keep the original complex coefficient unchanged.
    x = np.abs(np.asarray(real, dtype=np.float64))
    y = np.abs(np.asarray(imag, dtype=np.float64))
    largest = np.maximum(x, y)
    return (largest > 0) & (largest < np.sqrt(float(np.finfo(np.float32).tiny)))


@contextmanager
def precise_check():
    import mitsuba as mi
    from sionna.rt.path_solvers import field_calculator as fc
    checked(Path(fc.__file__), FIELD_SHA)
    cls = fc.FieldCalculator
    original = cls.compute_channel_coefficients

    def compute(*args, **kwargs):
        a, valid = original(*args, **kwargs)
        require(len(a) == len(a[0]) == 1, 'expected one antenna pattern')
        gain = a[0][0]
        return a, valid | mi.Bool(tiny(gain.real, gain.imag))

    cls.compute_channel_coefficients = compute
    try:
        yield
    finally:
        cls.compute_channel_coefficients = original


@contextmanager
def recover(evidence):
    # Single-process worker. Scope the second validity check to the missing
    # direct receivers only. Keep all ordinary batches and all echoes unchanged.
    import wifinav_ray_convergence as cv
    collect = cv.collect

    def guarded(world, g, fid, xyz, spec, log):
        rows = collect(world,g,fid,xyz,spec,log)
        if spec != (0,32,16):
            return rows
        require(len(rows)==len(xyz),'short direct batch')
        missing = [i for i,row in enumerate(rows) if not row]
        if missing:
            with precise_check():
                retry = collect(world,g,fid,xyz[missing],spec,log)
            require(len(retry)==len(missing),'short direct retry')
            for i,row in zip(missing,retry):
                require(len(row)==1 and not row[0][6],'unresolved direct path')
                gain = row[0][3]
                require(tiny(gain.real,gain.imag),'unexpected direct gain')
                evidence.append(dict(xyz=xyz[i].tolist(),real=gain.real,imag=gain.imag,
                                     depth=len(row[0][0])))
                rows[i] = row
        return rows

    cv.collect = guarded
    try:
        yield
    finally:
        cv.collect = collect


def solve(*args):
    evidence = []
    with base.grouping('pair'), recover(evidence):
        data, stats = base.SOLVE(*args)
    stats.update(recovered=evidence)
    return data,stats


def probe(dest):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    import wifinav_ray_convergence as cv
    folder = RUN/'val'
    rec = load(checked(folder/'grid.json',GRID))['floors'][FIELD]
    g = load(checked(radio.ROOT/rec['geometry'],rec['sha']))
    xyz = np.load(checked(folder/'grids'/(FIELD+'.npy'),rec['grid']))
    dest.mkdir()
    with TemporaryDirectory(dir=dest) as tmp:
        world,structure = make_scene(g,Path(tmp))
        pts = xyz[[FAIL]]
        for depth in (32,48,64):
            require(cv.collect(world,g,'L1',pts,(0,depth,16),[])==[[]],'failure changed')
        result,stats = solve(world,g,'L1',pts)
        radio.validate(result,1)
        require(len(stats['recovered'])==1 and (result['echoes'][:,:2]>0).all(),'recover')
        print('recovered',stats,result['clean'],flush=True)
        old, start, pin = wide.inputs(1,True)
        data,checks = solve(world,g,'L1',xyz[start:start+128])
        radio.validate(data,128)
        delta = base.compare(data,old)
        require(not checks['recovered'] and not any(delta['changed'].values()),'control drift')
        path = dest/'point.npz'
        sha = radio.archive(path,**result)
        write(dest/'verified.json',dict(script=digest(Path(__file__)),commit=radio.commit(),
              grid=GRID,point=FAIL,sha=sha,stats=stats,control=pin,delta=delta))
        print('control',delta,'receipt',digest(dest/'verified.json'),flush=True)


def authorize(path,sha):
    require(path.parent.parent==PARENT and path.name=='verified.json','probe path')
    receipt = load(checked(path,sha))
    require(receipt['script']==digest(Path(__file__)) and receipt['grid']==GRID and
            receipt['point']==FAIL and len(receipt['stats']['recovered'])==1 and
            not any(receipt['delta']['changed'].values()) and
            receipt['control']==wide.inputs(1,True)[2],'probe mismatch')
    with np.load(checked(path.parent/'point.npz',receipt['sha'])) as z:
        radio.validate(z,1)
        require((z['echoes'][:,:2]>0).all(),'probe echoes')
    return 'pair'


def worker(dest,grid,proof,index):
    meta = load(checked(RUN/'through_switch.json',proof))
    require(meta['runner']==digest(Path(__file__)) and meta['launcher']==digest(Path(wide.__file__))
            and meta['base']==digest(Path(base.__file__)),'solver drift')
    require(load(RUN/'config.json')['devices'][index]==os.environ['CUDA_VISIBLE_DEVICES'],'device')
    def compute(*args):
        arrays,stats = solve(*args)
        stats.update(batch_mode=meta['mode'],switch_sha=proof)
        return arrays,stats
    radio.compute = compute
    radio.worker(dest,grid)


def resume(path,sha):
    import wifinav_grid2_pipeline as production
    cfg = production.check_environment()
    old = load(checked(RUN/'batch_switch.json',PRIOR))
    checked(Path(previous.__file__),old['runner'])
    require(previous.acceptance(PARENT/old['receipt'],old['sha'])=='pair','previous mode')
    schedule = load(checked(RUN/'pipeline.json',old['pipeline']))
    checked(Path(production.__file__),schedule['driver'])
    checked(Path(production.nav.__file__),schedule['nav'])
    mode = authorize(path,sha)
    val = RUN/'val'
    record = RUN/'through_switch.json'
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
        runner=digest(Path(__file__)),launcher=digest(Path(wide.__file__)),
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
    cli.add_argument('action',choices=['resume','worker','probe'])
    cli.add_argument('path',type=Path)
    cli.add_argument('sha',nargs='?')
    cli.add_argument('proof',nargs='?')
    cli.add_argument('index',nargs='?',type=int)
    a = cli.parse_args()
    if a.action!='probe':
        require(a.sha and len(a.sha)==64,'receipt SHA required')
    if a.action=='probe':
        probe(a.path.resolve())
    elif a.action=='worker':
        worker(a.path.resolve(),a.sha,a.proof,a.index)
    else:
        with (RUN/'run.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                resume(a.path.resolve(),a.sha)
            except BaseException:
                log = RUN/f'failure_through_{os.getpid()}.log'
                log.write_text(traceback.format_exc())
                import wifinav_grid2_pipeline as production
                prev = load(RUN/'status.json')
                production.state(prev['split'],'halted',failure=log.name,previous=prev['stage'])
                raise
