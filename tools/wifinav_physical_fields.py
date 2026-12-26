"""Full 2 cm 192-probe gains, independent of effective power and service policy.

Run from the WiFiNav server checkout. The same immutable AP geometry, masks,
probe implementation and 5.21 GHz settings are used as in the walk sweep.
"""
from argparse import ArgumentParser
from functools import lru_cache
import json
import os
from pathlib import Path
import time
import multiprocessing

import numpy as np

from wifinav_scene_quality import checked, load, path_samples, sha
from wifinav_quality_mask import valid_cells
from wifinav_scene_sweep import gains, locations, PROBES, FREQ
from wifinav_screen_probes import disk, approved_overlay, add_walls

SWEEP = 'ca7e12ddd9c357b9bef030cfdca0d3db64e3b3a3192c2e711a5db9ee808ebdd4'
MASK = 'f19ae4f96e0b6a0c708be34e1f3e835051f78f42e6a715ed409459cdbcf8d48b'
BATCH = 5120


def chunks(n, step=BATCH):
    return [(i, min(n,i+step)) for i in range(0,n,step)]


def publish(file, **kwargs):
    temp = file.with_suffix(f'.{os.getpid()}.tmp')
    with temp.open('wb') as f:
        np.savez(f, **kwargs)
        f.flush()
        os.fsync(f.fileno())
    if file.exists():
        raise FileExistsError(file)
    os.replace(temp, file)


@lru_cache(maxsize=1)
def source(q):
    sweep = load(checked(q/'sweep.json', SWEEP))
    checked(q/'valid_cells.json', MASK)
    quality = load(checked(q/'quality.json', sweep['quality_sha']))
    records = load(checked(q/'input.json', quality['input_sha']))
    if (sweep['freq'] != FREQ or sweep['probes'] != PROBES or len(sweep['sites']) != 70
            or sum(len(quality['decisions'][k]['kept']) for k in sweep['sites']) != 944):
        raise ValueError('unexpected benchmark')
    return sweep,quality,records


@lru_cache(maxsize=1)
def surfaces(q,name):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    from run_objectnav_ap_radio import semantic_geometry, habitat_to_glb
    record = load(q/(name+'.json'))
    files = record['files']
    paths = {k:checked(Path(k), v) for k,v in files.items()}
    src = next(k for k in paths if k.endswith('.basis.glb'))
    patch,pin = approved_overlay(q,dict(source_ref=src.removeprefix('data/scene_datasets/'),
                                       source_sha256=files))
    stem = src.removesuffix('.basis.glb')
    raw,labels,_ = semantic_geometry(paths[stem+'.semantic.glb'],paths[stem+'.semantic.txt'])
    surface,tags = add_walls(raw,labels,patch)
    return surface,tags,habitat_to_glb,pin,files


@lru_cache(maxsize=1)
def context(q,key):
    survey,quality,inputs = source(q)
    r = inputs[key]
    sites = survey['sites'][key]
    if locations(r,quality['decisions'][key]['usable_sites']) != sites:
        raise ValueError('changed sites')
    scene,labels,convert,pin,files = surfaces(q,key.split('.')[0])
    if pin != survey['quality_sha'] or files != r['files']:
        raise ValueError('changed geometry')
    tx = convert([r['sites'][j] for j in sites],1.6)
    grid = np.load(checked(Path(r['grid']),r['sha']))
    rx = convert(grid,.6)
    if grid.shape != (r['n'],3):
        raise ValueError(key)
    # Check the previous walk solver's stored values for the three radios.
    with np.load(q/'sweep'/(key+'.npz')) as z:
        if (str(z['quality_sha']) != pin or z['sites'].tolist() != sites
                or z['freq'] != FREQ or not np.array_equal(z['offsets'],disk(PROBES))):
            raise ValueError('prior reference settings differ')
        points = [path_samples(r['paths'][j],grid[0,1])[0] for j in z['ids'].tolist()]
        sample = np.concatenate([.5*(p[1:]+p[:-1]) for p in points])+[0.,0.,.6]
        idx = np.unique(np.linspace(0,len(sample)-1,12,dtype=int))
        ref = z['gains'][:,idx]
    return tx,rx,scene,labels,sample[idx],ref


def one(args):
    q,dest,key,ap,lo,hi = args
    file = dest/'parts'/f'{key}.{ap}.{lo:06}.npz'
    if file.exists():
        return key,file
    tx,rx,surface,tags,sample,ref = context(q,key)
    n = hi-lo
    receivers = np.concatenate([rx[lo:hi],sample]) if lo==0 else rx[lo:hi]
    x = gains(surface,tags,tx[ap],receivers)
    err = 0.
    if lo==0:
        err = float(np.max(np.abs(x[n:]-ref[ap])))
        if err>1e-8:
            raise ValueError((key,ap,'previous sample mismatch',err))
    if not np.isfinite(x).all():
        raise ValueError(key)
    publish(file, gain=x[:n], bounds=[ap,lo,hi], key=key, sweep_sha=SWEEP, reference_error=err)
    return key,file


def jobs(q,dest,k):
    n = source(q)[2][k]['n']
    return [(q,dest,k,a,l,h) for a in range(3) for l,h in chunks(n)]


def validate(q,file,key):
    survey,quality,inputs = source(q)
    r = inputs[key]
    with np.load(file,allow_pickle=False) as z:
        if (z['grid_sha'] != r['sha'] or z['sweep_sha'] != SWEEP
                or z['quality_sha'] != survey['quality_sha'] or z['mask_sha'] != MASK
                or z['probes'] != PROBES or z['freq'] != FREQ or z['key'] != key
                or z['sites'].tolist() != survey['sites'][key]
                or z['gains'].shape != (3,r['n']) or not np.isfinite(z['gains']).all()
                or z['reference_error']>1e-8
                or not np.array_equal(z['valid'],valid_cells(q,key,Path(r['grid'])))):
            raise ValueError(file)
        return dict(sha=sha(file),valid=int(z['valid'].sum()),n=r['n'],reference_error=float(z['reference_error']))


def assemble(q,dest,key):
    survey,_,inputs = source(q)
    r = inputs[key]
    merged = np.empty((3,r['n']),dtype=float)
    err = 0.
    for _,_,_,a,l,h in jobs(q,dest,key):
        file = dest/'parts'/f'{key}.{a}.{l:06}.npz'
        with np.load(file,allow_pickle=False) as z:
            if (z['sweep_sha'] != SWEEP or z['key'] != key or z['bounds'].tolist() != [a,l,h]
                    or z['gain'].shape != (h-l,) or not np.isfinite(z['gain']).all()):
                raise ValueError(file)
            merged[a,l:h] = z['gain']
            err = max(err,float(z['reference_error']))
    if err>1e-8:
        raise ValueError(key)
    file = dest/'fields'/(key+'.npz')
    publish(file, gains=merged, valid=valid_cells(q,key,Path(r['grid'])), sites=survey['sites'][key],
            grid_sha=r['sha'], key=key, quality_sha=survey['quality_sha'], mask_sha=MASK, sweep_sha=SWEEP,
            reference_error=err, freq=FREQ, probes=PROBES)
    return validate(q,file,key)


def run(q,dest,workers,limit):
    start = time.monotonic()
    for part in ('fields','parts'):
        (dest/part).mkdir(exist_ok=True,parents=True)
    survey,_,inputs = source(q)
    keys = sorted(survey['sites'],key=lambda k:(inputs[k]['n'],k))[:limit]
    queue,remaining,records = [],{},{}
    for k in keys:
        target = dest/'fields'/(k+'.npz')
        if target.exists():
            records[k] = validate(q,target,k)
        else:
            items = jobs(q,dest,k)
            queue.extend(items)
            remaining[k] = len(items)
    print('begin',len(keys),len(queue),workers,flush=True)
    with multiprocessing.get_context('spawn').Pool(workers) as pool:
        for k,_ in pool.imap_unordered(one,queue,chunksize=1):
            remaining[k] -= 1
            if not remaining[k]:
                records[k] = assemble(q,dest,k)
                print('complete',len(records),k,records[k],round(time.monotonic()-start,1),flush=True)
    if set(records)!=set(keys):
        raise ValueError('incomplete fields')
    if limit is None:
        if sum(x['valid'] for x in records.values())!=7097632:
            raise ValueError('valid cell count')
        output = dest/'manifest.json'
        data = dict(floors=records, script_sha=sha(Path(__file__)),sweep_sha=SWEEP,mask_sha=MASK,
                    quality_sha=survey['quality_sha'],probes=PROBES,freq=FREQ)
        if output.exists():
            if load(output)!=data:
                raise ValueError(output)
        else:
            output.write_text(json.dumps(data,sort_keys=True,allow_nan=False)+'\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('destination',type=Path)
    parser.add_argument('--workers',type=int,default=12)
    parser.add_argument('--limit',type=int)
    a = parser.parse_args()
    run(a.source,a.destination,a.workers,a.limit)
