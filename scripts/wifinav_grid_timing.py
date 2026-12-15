"""Timing sample only. Never write a production field or replace the frozen graph."""
import argparse
import base64
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter as now

import numpy as np
from wifinav_radio_speed import BASE, PIN, ROOT, commit, digest, load, save, sample
from wifinav_val_complete import checked

PARENT = ROOT/'runtime/diagnostics/wifinav_grid_timing_20261215'
STEPS = (1,2,3,4,5)
SEED = 15027
BLOCKS = 24
HARD = 8


def inputs():
    m = load(checked(BASE/'manifest.json',PIN))
    floors = load(checked(BASE/'summary.json',m['summary']))['floors']
    for i,f in enumerate(floors):
        key = f['stem']+'.%02d'%(1+f['selected'])
        folder = BASE/key
        rec = load(checked(folder/'result.json',m['files'][key]))
        scene,fid,_ = key.split('.')
        name = 'channel/'+scene+'.geometry.json'
        yield i,key,fid,load(checked(folder/name,rec['files'][name])),rec


def output(root,conf):
    root.mkdir()
    save(root/'config.json',dict(commit=commit(),script=digest(Path(__file__)),
         input=PIN,seed=SEED,cm=STEPS,blocks=BLOCKS,max_misses_per_floor=HARD,**conf))


def index(root,keys):
    save(root/'manifest.json',dict(config=digest(root/'config.json'),
         files={k:digest(root/(k+'.json')) for k in keys}))


def grid(job):
    import habitat_sim
    from scipy.spatial import cKDTree
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from check_wifinav_cell_boundaries import cells
    out,i,key,fid,g,rec = job
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(g)))
    floor = g['floors'][fid]
    y = floor['y']
    lower,_ = finder.get_bounds()
    prefix = BASE/key/'new'
    meta = load(checked(prefix/(key[:-3]+'.json'),rec['sha']))
    with np.load(checked(prefix/(key[:-3]+'.npz'),meta['graph_sha'])) as z:
        p = z['points']
        edges = z['edges']
    rng = np.random.default_rng(SEED+i)
    draw = edges[rng.choice(len(edges),1024,replace=False)].tolist()
    extra = sum(len(r['extra']) for r in meta['tasks'])
    report = dict(common=len(edges),extra=extra,tasks=len(meta['tasks']),cm={})
    archive = {}
    for cm in STEPS:
        start = now()
        step = cm/100
        view = finder.get_topdown_view(step,y,g['config']['floor_tolerance_m'])
        r,c = np.nonzero(view)
        xyz = np.column_stack((float(lower[0])+c*step,np.full(len(c),y),float(lower[2])+r*step))
        seconds = now()-start
        if cm==5:
            m = floor['map']
            mask = np.unpackbits(np.frombuffer(base64.b64decode(m['walkable_bits']),dtype='u1'),
                                 count=m['width']*m['height']).reshape(m['height'],m['width'])
            rows,cols = np.nonzero(mask)
            expected = np.column_stack((cols,rows))*.05+m['first_center_xz']
            assert np.allclose(xyz[:,[0,2]],expected,rtol=0,atol=1e-7)
        idx = sample(len(xyz),SEED+10*i+cm,BLOCKS)
        archive[str(cm)] = xyz[idx]
        t = now()
        tree = cKDTree(xyz[:,[0,2]])
        tree_s = now()-t
        # Time geometric intersection only. Site IDs never serve as RSSI.
        t = now()
        parts = cells(p,draw,tree,np.arange(len(xyz)))
        elapsed = now()-t
        report['cm'][cm] = dict(n=len(xyz),grid_s=seconds,tree_s=tree_s,
            edges=len(draw),intervals=sum(map(len,parts.values())),edge_s=elapsed)
    arc = out/(key+'.npz')
    with arc.open('xb') as f:
        np.savez(f,**archive)
    save(out/(key+'.json'),dict(sha=digest(arc),**report))
    print(key,[v['n'] for v in report['cm'].values()],flush=True)
    return key


def geometry(out):
    output(out,dict(workers=8))
    t = now()
    with ProcessPoolExecutor(8) as pool:
        keys = list(pool.map(grid,[(out,*v) for v in inputs()]))
    assert len(keys)==10
    index(out,keys)
    print('grid and edge sample seconds',now()-t)


def trace(out,pin):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize,primary
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_ray_convergence import GROUPS,EXTRA,collect,evaluate,diagnose
    from wifinav_ray_refine import EXTRA as refill
    assert mi.variant()=='cuda_ad_mono_polarized'
    schedule = [a+tuple((k*1000,20,2) for k in b) for a,b in zip(GROUPS,EXTRA)]
    src = PARENT/'grid01'
    m = load(checked(src/'manifest.json',pin))
    cfg = load(checked(src/'config.json',m['config']))
    assert cfg['input']==PIN and cfg['script']==digest(Path(__file__))
    output(out,dict(grid=pin,gpu=os.environ['CUDA_VISIBLE_DEVICES'],groups=schedule,refill=refill))
    keys = []
    with TemporaryDirectory(dir=out) as tmp:
        for i,key,fid,g,_ in inputs():
            t = now()
            meta = load(checked(src/(key+'.json'),m['files'][key]))
            world,_ = make_scene(g,Path(tmp))
            setup = now()-t
            data,stats,misses,log = {},{},{},[]
            with np.load(checked(src/(key+'.npz'),meta['sha'])) as z:
                t = now()
                primary(world,g,fid,z['5'][:16],[])
                warm = now()-t
                for cm in np.roll(STEPS,i%5):
                    k = str(cm)
                    xyz = z[k]
                    t = now()
                    answer = np.asarray(primary(world,g,fid,xyz,log))
                    elapsed = now()-t
                    assert len(answer)==BLOCKS*16 and np.isfinite(answer[:,1]).all()
                    data[k] = answer
                    miss = np.isnan(answer[:,0])
                    misses[k] = xyz[miss]
                    stats[k] = dict(sample=len(xyz),primary_s=elapsed,missing=int(miss.sum()))
            pool = np.concatenate(list(misses.values()))
            ids = np.random.default_rng(SEED+i).choice(len(pool),min(HARD,len(pool)),replace=False)
            pts = pool[ids]
            extra_s = solve_s = 0.
            second = 0
            calls = []
            if len(pts):
                t = now()
                trials = [collect(world,g,fid,pts,spec,calls)
                          for spec in ((0,32,16),)+schedule[0]+schedule[1]]
                rows = list(zip(*trials))
                assert len(rows)==len(pts) and all(len(x[0])==1 for x in rows)
                p,n = map(np.array,zip(*(evaluate(v[0],v[1:10],v[10:]) for v in rows)))
                spread,flip,seen = diagnose(p,n)
                retry = np.flatnonzero((spread>3)|flip|~seen)
                solve_s = now()-t
                data.update(xyz=pts,powers=p,counts=n,retry=retry)
                second = len(retry)
                if second:
                    t = now()
                    extra = [collect(world,g,fid,pts[retry],spec,calls) for spec in sum(refill,())]
                    results = [evaluate(rows[j][0],rows[j][1:10]+v[:8],rows[j][10:]+v[8:])
                               for j,v in zip(retry,zip(*extra))]
                    assert len(results)==second
                    data['extended'] = np.array(results)
                    extra_s = now()-t
            arc = out/(key+'.npz')
            with arc.open('xb') as f:
                np.savez(f,**data)
            save(out/(key+'.json'),dict(cm=stats,setup_s=setup,warm_s=warm,sha=digest(arc),
                hard=len(pts),hard_s=solve_s,retry=second,retry_s=extra_s,primary_calls=log,calls=calls))
            keys.append(key)
            print(key,len(pool),len(pts),round(solve_s,2),second,round(extra_s,2),flush=True)
    assert len(keys)==10
    index(out,keys)


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('directory',type=Path)
    cli.add_argument('--grid-sha')
    args = cli.parse_args()
    out = args.directory.resolve()
    if not __debug__ or out.parent!=PARENT:
        raise ValueError('Use fresh project diagnostic directory with assertions on')
    if args.grid_sha:
        trace(out,args.grid_sha)
    else:
        geometry(out)
