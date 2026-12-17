"""Independent Train screen, with a fixed radio budget and protected original layouts."""
from pathlib import Path
import os
import sys
import time
from tempfile import TemporaryDirectory

import numpy as np
from wifinav_grid2 import checked, digest, load, write, commit, ROOT, archive
from wifinav_train_check import inputs, bounds, choose_site, GEO, baseline

SITES = 'd5895592128b27ddc57168bf9f6dda6238920256458fbf86ae95a7929ce33704'
COHORT = 'b32e988418b16a9b1a73355b263ed8f3f152875daa6da8c1ffb205bf84be5011'


def schedule(root):
    frozen=load(checked(root/'develop01/summary.json',COHORT))['results']
    sites=load(checked(root/'sites.json',SITES))['sites']
    active={}
    for key,r in frozen.items():
        if r['dev']:
            continue
        assert sites[key]['original_valid']
        if r['geometric'] and not r['before']['change']:
            active[key]=sites[key]['points']
    return active


def plan(root,out):
    out.mkdir()
    jobs=[]
    for key,points in schedule(root).items():
        for j,site in enumerate(points):
            jobs.append(dict(key=key,site=site,j=j))
    write(out/'plan.json',dict(commit=commit(),script=digest(Path(__file__)),cohort=COHORT,
         sites=SITES,geo=GEO,jobs=jobs,seed=86,rays=200000,depth=12,radio_step=.10))


def run(root,out):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize, primary, RAYS, DEPTH
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    plan=load(out/'plan.json')
    assert plan['commit']==commit() and plan['script']==digest(Path(__file__))
    assert RAYS==plan['rays'] and DEPTH==plan['depth']
    current=None
    with TemporaryDirectory(dir=out) as tmp:
        for i,job in enumerate(plan['jobs']):
            folder=out/str(i)
            try:
                folder.mkdir()
            except FileExistsError:
                continue
            start=time.monotonic()
            key=job['key']
            if key!=current:
                if current is not None:
                    del world,structure
                info,z=inputs(root,key)
                assert not info['dev']
                used=np.unique(z['ids'])
                xyz=z['rx'][used]
                g=load(checked(ROOT/info['geometry'],info['sha']))
                fid=key.split('.')[1]
                assert g['config']['ap_height_above_floor_m']==1.6 and g['config']['rx_height_above_floor_m']==.6
                world,structure=make_scene(g,Path(tmp))
                current=key
            g['floors'][fid]['candidates']=[job['site']]
            log=[]
            values=np.asarray(primary(world,g,fid,xyz,log))
            assert len(values)==len(xyz) and not np.isinf(values).any()
            assert np.array_equal(values[:,1]>0,np.isfinite(values[:,0]))
            sha=archive(folder/'signals.npz',used=used,db=values[:,0],paths=values[:,1])
            meta=dict(plan=digest(out/'plan.json'),sha=sha,n=len(values),missing=int(np.isnan(values[:,0]).sum()),
                      gpu=os.environ['CUDA_VISIBLE_DEVICES'],duration=time.monotonic()-start,log=log)
            write(folder/'done.json',meta)
            print(i,key,job['j'],len(xyz),meta['missing'],round(meta['duration'],2),flush=True)


def assess(root,out,dest):
    dest.mkdir()
    plan=load(out/'plan.json')
    assert plan['sites']==SITES and plan['geo']==GEO and plan['cohort']==COHORT
    sites=schedule(root)
    cohort=load(checked(root/'develop01/summary.json',COHORT))['results']
    files={}
    results={}
    for key,prev in cohort.items():
        if prev['dev']:
            continue
        info,z=inputs(root,key)
        groups=[row['lines'] for row in info['rows']]
        if key not in sites:
            fields=[baseline(info,z)]
        else:
            fields=[]
            for i,job in enumerate(plan['jobs']):
                if job['key']!=key:
                    continue
                assert job['j']==len(fields) and job['site']==sites[key][len(fields)]
                folder=out/str(i)
                meta=load(folder/'done.json')
                files[str(i)]=digest(folder/'done.json')
                assert meta['plan']==digest(out/'plan.json')
                db=np.full(len(z['rx']),np.nan)
                with np.load(checked(folder/'signals.npz',meta['sha'])) as v:
                    assert np.array_equal(v['used'],np.unique(z['ids']))
                    db[v['used']]=v['db']
                fields.append(db)
            assert len(fields)==len(sites[key])
        u=np.zeros(len(z['rx']),bool)
        reports=[bounds(info['probes'],z,db,u)[0] for db in fields]
        picked=choose_site(reports)
        pair=[bounds(groups,z,fields[j],u) for j in (0,picked)]
        for result in pair:
            for t,item in zip(info['rows'],result[1]):
                item['row']=t['row']
        report=dest/(key+'.json')
        write(report,dict(probes=reports,picked=picked,task_results=pair))
        results[key]=dict(active=key in sites,picked=picked,probes_before=reports[0],probes_after=reports[picked],
                          a=pair[0][0],b=pair[1][0],sha=digest(report))
        print(key,picked,reports[0]['change'],reports[picked]['change'],pair[0][0],pair[1][0])
    assert len(results)==10 and len(files)==len(plan['jobs'])
    totals=[{k:sum(r[name][k] for r in results.values()) for k in ('n','change','gain','over','unknown')}
            for name in ('a','b')]
    a,b=totals
    assert a['n']==b['n']==512
    improve=sum(r['b']['change']>r['a']['change'] for r in results.values())
    gate=b['change']-a['change']>=.05*a['n'] and improve>=5 and b['over']<=a['over'] and not (a['unknown']+b['unknown'])
    write(dest/'summary.json',dict(commit=commit(),plan=digest(out/'plan.json'),files=files,
                                   results=results,totals=totals,improved=improve,gate=gate))
    print(totals,improve,gate)


if __name__=='__main__':
    root=Path(sys.argv[2])
    folder=root/sys.argv[3]
    if sys.argv[1]=='assess':
        assess(root,folder,root/sys.argv[4])
    else:
        {'plan':plan,'run':run}[sys.argv[1]](root,folder)
