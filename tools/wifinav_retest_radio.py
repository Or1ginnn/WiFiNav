"""Matched sparse screen. Keep all ray misses, evidence flags and original coordinates."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter
import os
import time
import sys

import numpy as np

from wifinav_grid2 import checked, digest, load, commit, write, archive, ROOT, PINS
from wifinav_train_layout import NEW, BASE, PIN, geometry, sample
from wifinav_train_pairs import SITES, GEO
from wifinav_train_check import inputs

OLD=ROOT/'runtime/diagnostics/wifinav_spatial_20261217'
CANDIDATES={'77mMEyxhs44.L1':[0,1,4,12], 'sX9xad6ULKc.L1':[0,1,14]}
PRIOR='f29db9a03724dba11165709cb6f2cdf2728b4d05ac1096c2a14910b1cce43d1b'
SPECS=((0,32,16),(400000,20,8),(600000,20,8))


def fresh(root):
    root.mkdir()
    used={k.split('.')[0] for k in load(checked(OLD/'geo01/manifest.json',GEO))['files']}
    used.update(r['scene'] for r in load(checked(BASE/'audit_fix6_04/manifest.json',PIN))['scenes'])
    folder,sha=PINS['train']
    src=load(checked(NEW/folder/'manifest.json',sha))
    pool=[]
    refs={}
    for rec in src['scenes']:
        s=rec['scene']
        if rec['partition']!='train' or s in used or rec['signal_label_exclusion']:
            continue
        def source(kind):
            name=f'radio02/{s}.{kind}.json'
            return load(checked(NEW/name,rec['files'][name]))
        counts=Counter(t['floor'] for t in source('geometry')['tasks'])
        f=max(sorted(counts),key=counts.get)
        if counts[f]>=10:
            refs[s]=rec
            pool.append((source('radio')['floors'][f]['cells'],s,f,counts[f]))
    chosen=sample(pool)
    assert len({s for _,s,_,_ in chosen})==10
    write(root/'split.json',dict(pool=sorted(pool),excluded=sorted(used),selected=chosen,source=sha))
    jobs=[(root,(s+'.'+f,False,refs[s],n)) for _,s,f,n in chosen]
    with ProcessPoolExecutor(8) as workers:
        files=dict(workers.map(geometry,jobs))
    write(root/'manifest.json',dict(commit=commit(),files=files,split=digest(root/'split.json')))


def read(root,key):
    info=load(checked(root/(key+'.json'),load(root/'manifest.json')['files'][key]))
    with np.load(checked(root/(key+'.npz'),info['archive'])) as data:
        return info,dict(data)


def candidates(info,z):
    import drjit as dr
    from wifinav_ap_preview import check_mesh, zones, choose
    from run_objectnav_ap_radio import physical_mesh
    dr.set_thread_count(3)
    g=load(checked(ROOT/info['geometry'],info['sha']))
    f=info['key'].split('.')[1]
    original,=g['floors'][f]['candidates']
    pool=load(checked(ROOT/info['pool'],info['pool_sha']))['floors'][f]['candidates']
    old,=[i for i,q in enumerate(pool) if q['xyz']==original['xyz']]
    xyz=np.array([q['xyz'] for q in pool])
    ground,vertical,space,roof=check_mesh(physical_mesh(ROOT/'data/scene_datasets'/g['source_ref'])[0],xyz)
    area,d=zones(z['ground'],xyz[:,::2])
    valid=ground & vertical & space & roof & (d<=.03) & (abs(xyz[:,1]-g['floors'][f]['y'])<=.28)
    if not valid[old]:
        raise ValueError('invalid original site: '+info['key'])
    bands=np.full(len(xyz),-1)
    for b,ix in enumerate(np.array_split(np.flatnonzero(ground),3)):
        bands[ix]=b
    ids=choose(xyz[:,::2],old,valid,bands,area)
    count=4 if any(e['islands'] for group in info['probes'] for e in group) else 1
    return [dict(index=i,xyz=pool[i]['xyz']) for i in ids[:count]]


def plan(root,scope):
    out=root/scope
    out.mkdir()
    jobs=[]
    if scope=='known':
        geo=GEO
        prev=load(checked(OLD/'assess01/summary.json',PRIOR))
        src=load(checked(OLD/'pair01/plan.json',prev['plan']))
        for i,t in enumerate(src['jobs']):
            if t['j'] in CANDIDATES.get(t['key'],[]):
                jobs.append(dict(t,prior=i,done=prev['files'][str(i)]))
        assert len(jobs)==7 and src['sites']==SITES
    else:
        assert scope=='fresh'
        geo=digest(root/'geo/manifest.json')
        for k in load(root/'geo/manifest.json')['files']:
            for j,site in enumerate(candidates(*read(root/'geo',k))):
                jobs.append(dict(key=k,j=j,site=site))
    write(out/'plan.json',dict(commit=commit(),code=digest(Path(__file__)),scope=scope,
         geo=geo,jobs=jobs,seed=86,primary=[200000,12],specs=SPECS))
    print(len(jobs),digest(out/'plan.json'))


def direct_rows(collect,world,g,fid,points,logs,evidence):
    # A missing through path is not proof of either service or outage.
    # Keep the frozen precision retry. Do not increase the ray budget.
    from wifinav_through import precise_check,tiny
    rows=collect(world,g,fid,points,SPECS[0],logs)
    assert len(rows)==len(points)
    missing=[i for i,r in enumerate(rows) if not r]
    if missing:
        with precise_check():
            retry=collect(world,g,fid,points[missing],SPECS[0],logs)
        assert len(retry)==len(missing)
        for i,row in zip(missing,retry):
            if not row:
                evidence.append(dict(xyz=points[i].tolist(),unresolved=True))
                continue
            assert len(row)==1 and not row[0][6]
            gain=row[0][3]
            assert tiny(gain.real,gain.imag)
            evidence.append(dict(xyz=points[i].tolist(),real=gain.real,imag=gain.imag,depth=len(row[0][0])))
            rows[i]=row
    return rows


def run(root,scope,retry=None):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    import wifinav_ray_convergence as cv
    from wifinav_radio_fast import initialize, primary, RAYS, DEPTH
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    out=root/scope
    p=load(out/'plan.json')
    assert p['primary']==[RAYS,DEPTH] and p['scope']==scope and p['seed']==86
    assert list(map(tuple,p['specs']))==list(SPECS)
    pin=digest(out/'plan.json')
    if retry is not None:
        from wifinav_retest_assess import PINS as plans
        assert pin==plans[scope] and 0<=retry<len(p['jobs'])
        assert not (out/str(retry)/'done.json').exists()
        out=root/(scope+'_retry')
        out.mkdir(exist_ok=True)
    else:
        assert p['code']==digest(Path(__file__))
    if scope=='fresh':
        checked(root/'geo/manifest.json',p['geo'])
    current=None
    with TemporaryDirectory(dir=out) as tmp:
        for i,job in enumerate(p['jobs']):
            if retry is not None and retry!=i:
                continue
            folder=out/str(i)
            try:
                folder.mkdir()
            except FileExistsError:
                if retry is not None:
                    raise
                continue
            start=time.monotonic()
            key=job['key']
            if key!=current:
                if current is not None:
                    del world,structure
                info,z=inputs(OLD,key) if scope=='known' else read(root/'geo',key)
                used=np.unique(z['ids'])
                xyz=z['rx'][used]
                g=load(checked(ROOT/info['geometry'],info['sha']))
                fid=key.split('.')[1]
                assert g['config']['ap_height_above_floor_m']==1.6 and g['config']['rx_height_above_floor_m']==.6
                world,structure=make_scene(g,Path(tmp))
                current=key
            g['floors'][fid]['candidates']=[job['site']]
            logs=[]
            if 'prior' in job:
                path=OLD/'pair01'/str(job['prior'])
                meta=load(checked(path/'done.json',job['done']))
                with np.load(checked(path/'signals.npz',meta['sha'])) as f:
                    assert np.array_equal(used,f['used'])
                    db=f['db']
            else:
                db=np.asarray(primary(world,g,fid,xyz,logs))[:,0]
            assert not np.isinf(db).any()
            ix=np.flatnonzero(np.isnan(db))
            print('start',i,key,job['j'],len(db),len(ix),flush=True)
            powers=np.empty((len(ix),3))
            counts=np.zeros_like(powers,dtype=int)
            evidence=[]
            for first in range(0,len(ix),64):
                block=ix[first:first+64]
                rows=direct_rows(cv.collect,world,g,fid,xyz[block],logs,evidence)
                groups=[rows]+[cv.collect(world,g,fid,xyz[block],s,logs) for s in SPECS[1:]]
                assert all(len(group)==len(block) for group in groups)
                for j,(straight,a,b) in enumerate(zip(*groups),first):
                    if not straight:
                        powers[j]=np.nan
                        counts[j]=[-1,-1,-1]
                        continue
                    assert len(straight)==1 and not straight[0][6]
                    powers[j],counts[j]=cv.evaluate(straight,[a],[b])
            clean=db.copy()
            clean[ix]=powers[:,2]
            missing=sum(bool(x.get('unresolved')) for x in evidence)
            assert not np.isinf(clean).any() and np.isnan(clean).sum()==missing
            mask=np.zeros(len(db),bool)
            if len(ix):
                spread,flip,seen=cv.diagnose(powers,counts)
                mask[ix]=flip|~seen|(spread>3)
            sha=archive(folder/'signals.npz',used=used,db=db,clean=clean,mask=mask,ix=ix,powers=powers,counts=counts)
            write(folder/'done.json',dict(commit=commit(),code=digest(Path(__file__)),plan=pin,sha=sha,n=len(db),
                  unresolved=missing,job=i,site=job['site'],
                  missing=len(ix),uncertain=int(mask.sum()),gpu=os.environ['CUDA_VISIBLE_DEVICES'],
                  seconds=time.monotonic()-start,logs=logs,recover=evidence))
            print('done',i,key,job['j'],len(db),len(ix),mask.sum(),round(time.monotonic()-start,2),flush=True)


if __name__=='__main__':
    cmd,root,scope,*extra=sys.argv[1:]
    if cmd=='retry':
        i,=extra
        run(Path(root),scope,int(i))
    elif cmd=='geometry':
        fresh(Path(root)/'geo')
    else:
        {'plan':plan,'run':run}[cmd](Path(root),scope)
