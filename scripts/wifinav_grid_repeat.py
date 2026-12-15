"""Repeat slow paired retries and compare the same receiver solver at 2 cm and 10 cm."""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter as now

import numpy as np

from wifinav_grid_timing import (PARENT, BASE, checked, commit, digest, inputs,
                                  load, sample, save)


def run(out,pin):
    if not __debug__ or out.parent!=PARENT:
        raise ValueError("Fresh output under the timing directory required")
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize,primary
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_ray_convergence import collect,evaluate
    import drjit as dr
    assert mi.variant()=='cuda_ad_mono_polarized'
    src = PARENT/'gpu01'
    grid = PARENT/'grid01'
    m = load(checked(src/'manifest.json',pin))
    cfg = load(checked(src/'config.json',m['config']))
    geo = load(checked(grid/'manifest.json',cfg['grid']))
    out.mkdir()
    save(out/'config.json',dict(commit=commit(),script=digest(Path(__file__)),
         source=pin,gpu=os.environ['CUDA_VISIBLE_DEVICES'],repeat=2))
    stats = {k:load(checked(src/(k+'.json'),sha)) for k,sha in m['files'].items()}
    # Fixed at the first observed slow paired retry in the pilot.
    selected = {'RaYrxWt5pR1.L1.03'}
    assert stats[next(iter(selected))]['retry']==2
    result = {}
    with TemporaryDirectory(dir=out) as tmp:
        for i,key,fid,g,rec in inputs():
            if key not in selected:
                continue
            meta = load(checked(grid/(key+'.json'),geo['files'][key]))
            with np.load(checked(grid/(key+'.npz'),meta['sha'])) as z:
                fine = z['2'][:320]
            name = 'channel/'+key[:-3]+'.npz'
            with np.load(checked(BASE/key/name,rec['files'][name])) as z:
                old = z['xyz']
                coarse = old[sample(len(old),8615+i)]
            with np.load(checked(src/(key+'.npz'),stats[key]['sha'])) as z:
                pts = z['xyz']
                ix = z['retry']
                reference = z['extended']
                control = z['2'][:320]
            world,_ = make_scene(g,Path(tmp))
            primary(world,g,fid,coarse[:16],[])
            times = {k:[] for k in ('2cm','10cm','hard','retry')}
            for j in range(2):
                for k in (('2cm','10cm') if j==0 else ('10cm','2cm')):
                    dr.sync_thread()
                    t = now()
                    a = np.asarray(primary(world,g,fid,fine if k=='2cm' else coarse,[]))
                    dr.sync_thread()
                    times[k].append(now()-t)
                    if k=='2cm':
                        assert np.array_equal(a,control,equal_nan=True)
                log = []
                t = now()
                specs = [[0,32,16]]+sum(cfg['groups'],[])
                raw = [collect(world,g,fid,pts,s,log) for s in specs]
                rows = list(zip(*raw))
                for r in rows:
                    evaluate(r[0],r[1:10],r[10:])
                dr.sync_thread()
                times['hard'].append(now()-t)
                t = now()
                ext = [collect(world,g,fid,pts[ix],s,log) for s in sum(cfg['refill'],[])]
                answers = np.asarray([evaluate(rows[k][0],rows[k][1:10]+v[:8],rows[k][10:]+v[8:])
                                      for k,v in zip(ix,zip(*ext))])
                dr.sync_thread()
                times['retry'].append(now()-t)
                assert np.array_equal(answers,reference)
            result[key] = dict(times=times,retry=len(ix),hard=len(pts))
            print(key,result[key],flush=True)
    save(out/'summary.json',result)
    save(out/'manifest.json',dict(config=digest(out/'config.json'),summary=digest(out/'summary.json')))


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    cli.add_argument('pin')
    args = cli.parse_args()
    run(args.out.resolve(),args.pin)
