"""Compare archived, full replay, and sparse replay at identical 2 cm coordinates."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np

import wifinav_swap25 as radio
from wifinav_batch2 import compare, grouping
from wifinav_grid2 import ROOT, archive, checked, commit, compute, digest, load, ranges, require, validate, write
from wifinav_through import recover, tiny


PARENT = ROOT/'runtime/diagnostics'
PREFIX = 'wifinav_task_ap_20261219_'
SEED = 'wifinav-radio-pair-01'
VARIANT = 'cuda_ad_mono_polarized'
PLANS = {
    'smoke01': 'c1a508c0e152ec22ceff839bfd5c154e3bf7ddf3f4ea948d683bba8431904828',
    'pilot01': '1763c70eff9590ca9bf039decd403d46d147e6f1db5e88331dd88ea2adfdba50',
}
SMOKE_SOLVE = '81b2b47098a0a293afbed08a9388f539004169c2c16020b60cdc0f75b5fa69d4'
ROUTE = PARENT/(PREFIX+'full02')/'sparse_smoke02'
ROUTE_PIN = 'bc4ff12f38eaf176d9cc89061b83ed38c9d854dc62f16cdd0741d028465bcdb6'
# Three distinct smoke sites. A completed pilot block adds actual uncertainty,
# which none of the smoke receipts contains. Do not read in-progress blocks.
BLOCKS = (
    ('smoke01','XB4GS9ShBRE.L1.12',11264,'b1f60b09dfb41b871241e040a49eeb99a6362437a9ff84ddf4d5e777dc343c09'),
    ('smoke01','XB4GS9ShBRE.L3.7',7168,'ad423182481cf04851822bc59beea19494ff9948af836f187def967f5e683496'),
    ('smoke01','mL8ThkuaVTM.L1.31',15360,'d77b2d4ad57f2a3808b3c145155ed5db99a19496b7c58c9f19fe0869845554cf'),
    ('pilot01','MHPLjHsuG27.L2.31',2048,'55911abe4e4525a22f7c628a4ce9123ff5a7f9dd987543b009a5349c9e1c74ea'),
)
THRESHOLDS = (-75, -67)
SIZE = 64


def block(case):
    batch,key,start,receipt_hash = case
    root = PARENT/(PREFIX+batch)/'final'
    p = load(checked(root/'plan.json',PLANS[batch]))
    require((p['stage'],p['step'],p['spec'],p['code'])==
            ('final',.02,radio.SPEC,digest(Path(radio.__file__))), 'source plan or radio code changed')
    job, = (j for j in p['jobs'] if j['key']==key)
    require(job['site']['rank']!=job['prior']['rank'], 'expected newly simulated AP')
    if batch=='smoke01':
        m = load(checked(root/'manifest.json',SMOKE_SOLVE))
        s = load(checked(root/'solved'/(key+'.json'),m['files'][key]))
        require(m['plan']==s['plan']==PLANS[batch] and s['job']==job
                and s['blocks'][str(start)]==receipt_hash,'smoke block disagrees with solved manifest')
    folder = root/key/str(start)
    receipt = load(checked(folder/'done.json',receipt_hash))
    end = receipt['end']
    require((receipt['plan'],receipt['key'],receipt['start'])==(PLANS[batch],key,start)
            and (start,end) in ranges(job['n']),'radio receipt mismatch')
    with np.load(checked(folder/'rx.npz',receipt['sha']),allow_pickle=False) as z:
        data = dict(z)
    require(validate(data,end-start)==receipt['counts'] and
            all(tiny(v['real'],v['imag']) for v in receipt['records']), 'invalid archive')
    return job,receipt,data


def select(case, job, a):
    batch,key,start,_ = case
    db = a['clean']
    hard = ~np.isfinite(a['primary'][:,0])
    route = np.zeros(len(db),dtype=bool)
    if batch=='smoke01':
        m = load(checked(ROUTE/'manifest.json',ROUTE_PIN))
        floor = job['floor']
        rec = load(checked(ROUTE/(floor+'.json'),m['files'][floor]))
        require(rec['grid']==job['rx'] and rec['mesh']==job['mesh'],'route receiver IDs use another grid')
        route[[i-start for i in rec['site_receivers'][key] if start<=i<start+len(db)]] = True

    rng_key = [sha256(f'{SEED}:{batch}:{key}:{start+i}'.encode()).digest() for i in range(len(db))]
    available = set(range(len(db)))
    draws = {}

    def take(name, mask, count, distance=None):
        rank = ((lambda i: (distance[i],rng_key[i])) if distance is not None else (lambda i: rng_key[i]))
        picked = sorted((i for i in available if mask[i]),key=rank)[:count]
        available.difference_update(picked)
        draws[name] = picked

    take('uncertain',a['uncertain'],8)
    take('hard',hard,12)
    for t in THRESHOLDS:
        d = abs(db-t)
        take('near_'+str(t),d<=1.5,10,d)
    take('route',route,16)
    take('other',np.ones(len(db),dtype=bool),min(SIZE,len(db))-sum(map(len,draws.values())))
    chosen = np.array(sorted(i for values in draws.values() for i in values),dtype=int)
    require(len(chosen)==min(SIZE,len(db)),'sample size mismatch')
    coverage = dict(route=int(route[chosen].sum()),hard=int(hard[chosen].sum()),
                    uncertain=int(a['uncertain'][chosen].sum()),
                    near={str(t):int((abs(db[chosen]-t)<=1.5).sum()) for t in THRESHOLDS})
    return chosen,draws,coverage


def inputs(job):
    grid,_ = radio.sources()
    floor = job['floor']
    require(job['rx']==grid[floor]['grid'] and job['n']==grid[floor]['n'],'2 cm grid changed')
    return radio.inputs(dict(job,key=floor,grid=job['rx']),grid)


def frozen_case(case):
    batch,key,start,pin = case
    job,receipt,data = block(case)
    _,_,xyz = inputs(job)
    chosen,draws,coverage = select(case,job,data)
    ids = chosen+start
    return dict(batch=batch,key=key,job=job,start=start,end=receipt['end'],receipt=pin,
                archived_array=receipt['sha'],archive_gpu=receipt['gpu'],draws=draws,coverage=coverage,
                receiver_ids=ids.tolist(),xyz=xyz[ids].tolist())


def prepare(out):
    cases = [frozen_case(case) for case in BLOCKS]
    require(all(sum(c['coverage'][k] for c in cases)>0 for k in ('route','hard','uncertain')) and
            all(sum(c['coverage']['near'][str(t)] for c in cases)>0 for t in THRESHOLDS),'missing calibration stratum')
    out.mkdir()
    write(out/'protocol.json',dict(commit=commit(),script=digest(Path(__file__)),plans=PLANS,
          smoke_solve=SMOKE_SOLVE,route_inventory=ROUTE_PIN,seed=SEED,max_points_per_case=SIZE,
          variant=VARIANT,grouping='pair',thresholds=THRESHOLDS,cases=cases,
          scope='same-coordinate calibration only; does not approve sparse simulation'))
    print('protocol',digest(out/'protocol.json'),[c['coverage'] for c in cases],flush=True)


def on_cells(data, ix):
    """Align hard-point arrays by receiver, padding unsupported evidence only."""
    n = len(data['clean'])
    source = {k: data[k] for k in ('clean','primary','uncertain')}
    h = data['hard']
    for k in ('powers','echoes','retry'):
        v = data[k]
        aligned = np.full((n,*v.shape[1:]),np.nan,dtype=float)
        aligned[h] = v
        source[k] = aligned
    return {k:v[ix] for k,v in source.items()}


def differences(a,b):
    d = abs(a['clean']-b['clean'])
    result = compare(a,b)
    old_ok,new_ok = np.isfinite(a['primary'][:,0]),np.isfinite(b['primary'][:,0])
    both = old_ok & new_ok
    result.update(points=len(d),within_0_01=int((d<=.01).sum()),median_db=float(np.median(d)),
                  p95_db=float(np.percentile(d,95)),primary_missing_to_present=int((~old_ok & new_ok).sum()),
                  primary_present_to_missing=int((old_ok & ~new_ok).sum()),
                  primary_max_db=float(max(abs(a['primary'][both,0]-b['primary'][both,0]),default=0.)),
                  primary_path_count_changes=int((a['primary'][:,1]!=b['primary'][:,1]).sum()))
    return result


def run_case(out, i, spec, baseline_case, make_scene):
    job,receipt,old = block(baseline_case)
    g,fid,rx = inputs(job)
    s,e = spec['start'],spec['end']
    ix = np.asarray(spec['receiver_ids'],dtype=int)-s
    xyz = rx[s:e]
    require(np.array_equal(xyz[ix],spec['xyz']),'frozen sparse coordinates changed')
    filename = f'pair{i:02d}'
    t = monotonic()
    with TemporaryDirectory(dir=out) as tmp:
        world,structure = make_scene(g,Path(tmp))
        setup = monotonic()-t
        measurements = {}
        for kind,points in (('dense',xyz),('sparse',xyz[ix])):
            t = monotonic()
            evidence = []
            with grouping('pair'), recover(evidence):
                data,stats = compute(world,g,fid,points)
            seconds = monotonic()-t
            counts = validate(data,len(points))
            require(all(tiny(x['real'],x['imag']) for x in evidence),'invalid direct recovery')
            sha = archive(out/f'{filename}_{kind}.npz',xyz=points,**data)
            measurements[kind] = (data,dict(array=sha,seconds=seconds,counts=counts,stats=stats,records=evidence))
        del world, structure
    dense,dmeta = measurements['dense']
    sparse,smeta = measurements['sparse']
    c = compare(old,dense)
    c.update(stats_equal=dmeta['stats']==receipt['stats'],direct_evidence_equal=dmeta['records']==receipt['records'])
    subset = differences(on_cells(dense,ix),on_cells(sparse,np.arange(len(ix))))
    row = dict(case=spec,setup_seconds=setup,dense=dmeta,sparse=smeta,archive_vs_dense=c,dense_vs_sparse=subset,
               archive_vs_sparse=differences(on_cells(old,ix),on_cells(sparse,np.arange(len(ix)))))
    write(out/(filename+'.json'),row)
    print(filename,spec['key'],s,'dense',round(dmeta['seconds'],2),'sparse',round(smeta['seconds'],2),
          'max dB',subset['max_db'],'flips',subset['flips'],flush=True)
    return row,digest(out/(filename+'.json'))


def run(out,pin):
    require(os.environ.get('WIFINAV_RAY_VARIANT')==VARIANT,'wrong ray variant')
    device = os.environ.get('CUDA_VISIBLE_DEVICES','')
    require(bool(device) and ',' not in device,'expected one GPU assigned by the project runner')
    p = load(checked(out/'protocol.json',pin))
    require(p['script']==digest(Path(__file__)) and p['commit']==commit() and
            p['cases']==[frozen_case(case) for case in BLOCKS],'protocol drift')
    dest=out/'replay'
    dest.mkdir()
    import mitsuba as mi
    mi.set_variant(VARIANT)
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_radio_fast import initialize
    initialize()
    rows, files = [], {}
    for i,(spec,case) in enumerate(zip(p['cases'],BLOCKS)):
        row,sha = run_case(dest,i,spec,case,make_scene)
        rows.append(row)
        files[f'pair{i:02d}.json'] = sha
    summary = dict(commit=commit(),protocol=pin,gpu=device,files=files,
        points=sum(r['dense_vs_sparse']['points'] for r in rows),
        archive_dense_identical=all(not any(r['archive_vs_dense']['changed'].values()) for r in rows),
        archive_dense_stats_and_recovery_identical=all(r['archive_vs_dense']['stats_equal'] and
            r['archive_vs_dense']['direct_evidence_equal'] for r in rows),
        sparse_dense_identical=all(not any(r['dense_vs_sparse']['changed'].values()) for r in rows),
        sparse_max_db=max(r['dense_vs_sparse']['max_db'] for r in rows),
        sparse_uncertainty_changes=sum(r['dense_vs_sparse']['changed']['uncertain'] for r in rows),
        sparse_flips={str(t):sum(r['dense_vs_sparse']['flips'][str(t)] for r in rows) for t in THRESHOLDS},
        dense_seconds=sum(r['dense']['seconds'] for r in rows),sparse_seconds=sum(r['sparse']['seconds'] for r in rows),
        scope='calibration only; no coverage, ranking, or full-production speed guarantee')
    write(dest/'manifest.json',summary)
    print(summary,digest(dest/'manifest.json'),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['prepare','run'])
    parser.add_argument('output',type=Path)
    parser.add_argument('--pin',help='prepared protocol SHA-256; required for run')
    a=parser.parse_args()
    out=a.output.resolve()
    require(PARENT in out.parents and __debug__,'use a fresh project diagnostics directory, with assertions enabled')
    if a.command=='prepare':
        prepare(out)
    else:
        require(bool(a.pin),'run requires --pin from prepare')
        run(out,a.pin)
