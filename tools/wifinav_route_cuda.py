"""CUDA graph integration, CPU state search, separate 2 cm route generation."""
import fcntl
import os
from pathlib import Path
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing as mp
import numpy as np

import wifinav_chords as chords
import wifinav_route_native as native
import wifinav_through as through
import wifinav_grid2_pipeline as prod
from wifinav_grid2_pipeline import (RUN, ROOT, PARENT, radio, nav, load, checked, digest, write,
    pinned, require, check_environment, state, review)

BASE = PARENT/'routegpu01'
RADIO = 'e8386e64d01e7a6c318981cba8d8df5d1096ef7f58a056fa375e1781cd7e51b9'
PROBE = 'a5487c7afd1f06f42a1ceec2662aaa64c729e30b6a4a7e0813804ba346a091ab'
ROW = '6d01aea60cadec79039d7d1e6e01c4f893f82365e0a669fe0653166420978783'
LIB = '55ef941a358b0062ef0ec25ed0af6ffb6c49cc6b3d45fe1a521b80ec34935099'
FOLDER = 'navigation_cuda01'
NATIVE = BASE/'search.so'
SO = BASE/'chords.so'
ENGINE = None


def verify_assets():
    checked(RUN/'val/manifest.json',RADIO)
    checked(BASE/'probe.log',PROBE)
    checked(BASE/'row11.json',ROW)
    checked(SO,LIB)
    return {**prod.spatial_pins(), **{p.name:digest(p) for p in [
        Path(__file__),Path(chords.__file__),chords.SOURCE,Path(native.__file__),
        native.SOURCE,SO,NATIVE,Path(nav.__file__),Path(prod.__file__)]}}


def init_worker(devices, assets):
    global ENGINE
    idx = mp.current_process()._identity[-1]
    os.environ['CUDA_VISIBLE_DEVICES']=devices[(idx-1)%len(devices)]
    require(verify_assets()==assets,'changed route code')
    ENGINE=chords.Engine(SO,True)
    chords.install(ENGINE)
    # Both CPU and CUDA overlays use the same spatial search.


def job(args):
    split,k,rec,out,sha,dest,ctx=args
    start=time.monotonic()
    ENGINE.count.clear()
    print('start',k,os.getpid(),os.environ['CUDA_VISIBLE_DEVICES'],flush=True)
    try:
        result=nav.job(args)
        if split=='val' and k=='LT9Jq6dN3Ea.L3':
            row,=[r for r in load(dest/(k+'.json'))['rows'] if r['row']==11]
            prior=load(checked(BASE/'row11.json',ROW))
            require(row['metric']==nav.METRIC and row['category']==prior['category']
                    and row['reference_m']==prior['reference_m'] and
                    row['route'][::len(row['route'])-1]==prior['route'][::len(prior['route'])-1],
                    'row 11 endpoint regression')
        print('finished',k,dict(ENGINE.count),round(time.monotonic()-start,2),flush=True)
        return result
    except BaseException:
        print('failure',k,traceback.format_exc(),flush=True)
        raise


def run_routes(split, floors, data, protocol):
    out=RUN/split
    dest=out/FOLDER
    dest.mkdir(exist_ok=True)
    state(split,'routes',folder=FOLDER)
    cfg=check_environment()
    assets=verify_assets()
    record=dest/'method.json'
    commit=load(record)['commit'] if record.exists() else radio.commit()
    method=pinned(record,dict(assets=assets,commit=commit,probe=PROBE,row11=ROW,
         roundoff_fraction=float(chords.DUST),order='lexicographic xz',workers=prod.WORKERS,
         prior=protocol,split=split,devices=cfg['devices']))
    ctx=dict(protocol=protocol,radio=digest(out/'manifest.json'),grid=data['grid'],method=method)
    jobs=[(split,k,r,out,data['files'][k]['sha'],dest,ctx) for k,r in
          sorted(floors.items(),key=lambda pair:-pair[1]['n'])]
    devices=cfg['devices']
    require(radio.inspect_cards([0,1,2])==devices,'route GPU availability')
    with ProcessPoolExecutor(prod.WORKERS,initializer=init_worker,
                             initargs=(devices,assets),mp_context=mp.get_context('spawn')) as pool:
        pending=[pool.submit(job,j) for j in jobs]
        try:
            results=dict(f.result() for f in as_completed(pending))
        except BaseException:
            traceback.print_exc()
            for future in pending:
                future.cancel()
            raise
    require(verify_assets()==assets,'changed assets')
    checked(record,method)
    chords.install(None)
    state(split,'auditing')
    # Re-read all files and score each saved route against the actual field again.
    from wifinav_v2_routes import Field
    reports = {}
    for k,r in floors.items():
        doc = load(checked(dest/(k+'.json'),results[k]))
        checked(dest/(k+'.npz'),doc['graph'])
        require(doc['context']==ctx,k)
        g = load(checked(ROOT/r['geometry'],r['sha']))
        raw = {t['source_row']:t for t in g['tasks'] if t['floor']==k.split('.')[1]}
        field = Field(out/'fields'/(k+'.npz'),dict(sha256=data['files'][k]['sha']))
        prod.audit_saved_rows(field,out/'fields'/(k+'.npz'),raw,doc['rows'])
        reports[k] = doc
    report = review(split,floors,reports)
    report['signal'] = {x:sum(d['counts'][x] for d in data['files'].values())
                        for x in ('n','hard','extra','spread3','uncertain','through')}
    summary = pinned(dest/'summary.json',report)
    require(not report['sensitive'],'uncertainty changes a route pass/fail, review required')
    require(not (out/'STOP').exists(),'paused')
    checked(out/'manifest.json',ctx['radio'])
    checked(out/'grid.json',ctx['grid'])
    checked(RUN/'pipeline.json',protocol)
    check_environment()
    cert = dict(split=split,context=ctx,summary=summary,files=results,tasks=report['tasks'])
    return pinned(dest/'manifest.json',cert)


def release(split,protocol,sha):
    root = RUN/split/FOLDER
    doc = load(checked(root/'manifest.json',sha))
    ctx = doc['context']
    checked(root.parent/'manifest.json',ctx['radio'])
    checked(root.parent/'grid.json',ctx['grid'])
    report = load(checked(root/'summary.json',doc['summary']))
    require(doc['split']==split and ctx['protocol']==protocol and report['sensitive']==0 and
            report.get('spatial_pins')==prod.spatial_pins() and
            report.get('spatial_over')==report['guarded_over'][2] and
            doc['tasks']==report['tasks']==radio.EXPECTED[split][2] and
            len(doc['files'])==radio.EXPECTED[split][1],'incomplete approval')
    state(split,'certified',navigation=sha)



def resume():
    check_environment()
    verify_assets()
    # Reuse the exact authenticated radio solver and its Val-before-Train barrier.
    proof=load(checked(RUN/'through_switch.json',
          'e8d201d5cab68de0b05043ee179a3d25aa73d6a0aa789584894b8b7c793994a1'))
    prod.run_routes=run_routes
    prod.release=release
    through.resume(PARENT/proof['report'],proof['sha'])


if __name__=='__main__':
    require(__debug__ and Path.cwd()==ROOT,'run with checks from root')
    with (RUN/'run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            resume()
        except BaseException:
            log=RUN/f'failure_cuda_{os.getpid()}.log'
            log.write_text(traceback.format_exc())
            prev=load(RUN/'status.json')
            state(prev['split'],'halted',failure=log.name,previous=prev['stage'])
            raise
