"""Audit paired map probes before any task comparison. Export data only."""
from pathlib import Path
import sys
import numpy as np

from wifinav_branch_dense import BATCH,PLAN,receiver,checked,load,write,commit,digest,SRC,FIRST
from wifinav_dense_radio import SOURCE,PIN
from wifinav_retest_assess import data
from wifinav_retest_radio import read
from wifinav_site_report import floor_map,pack
from wifinav_trade_sites import compare,stats,select
from wifinav_site import probe_ids
from wifinav_trade import evaluate
from wifinav_dense_report import profile
from scipy.spatial import cKDTree


def audit(output,another=None):
    assert not output.exists()
    cfg=load(checked(BATCH/'fresh/plan.json',PLAN))
    screen=load(checked(BATCH/'fresh/screen.json',cfg['screen']))
    old=load(checked(SOURCE/'fresh/plan.json',PIN))
    floors=[]
    files={'old':{},'new':{}}
    batches=[(SOURCE,old,PIN,'old'),(BATCH,cfg,PLAN,'new')]
    if another:
        root=BATCH.parent/'structure01'
        plan=load(checked(root/'fresh/plan.json',str(another)))
        assert plan['structure'] and plan['prior']==PLAN and plan['geo']==old['geo']
        screen=load(checked(root/'fresh/screen.json',plan['screen']))
        files['structure']={}
        batches.append((root,plan,str(another),'structure'))
    for k,s in screen.items():
        if 'skip' in s:
            continue
        info,z=read(BATCH/'geo',k)
        groups=info['probes']
        ids=probe_ids(groups,z)
        reports={}
        sites=[]
        for folder,setup,stamp,receipt in batches:
            for i,j in enumerate(setup['jobs']):
                if j['key']!=k:
                    continue
                meta=load(folder/'fresh'/str(i)/'done.json')
                assert meta['site']==j['site'] and meta['code']==setup['code'] and meta['commit']==setup['commit']
                (db,u),_,_=data(folder,'fresh',i,z,files[receipt],plan_pin=stamp)
                assert np.isfinite(db[ids]).all()
                rows=[compare(g,z,db,u) for g in groups]
                r=stats(rows)
                r['clean']=sum(not t['base']['uncertain'] and t['base']['exposed']==0 for t in rows)
                r['geofail']=sum(t['base']['low']>2.05 for t in rows)
                reports[j['j']]=r
                sites.append(dict(**j['site'],id=j['j'],report=r))
        assert sites[-1]['index']==s['proposed']['index'] and sites[0]['id']==0
        choice=select(reports)
        floors.append(dict(key=k,grid=floor_map(z['ground']),sites=sites,chosen=choice,
                           valid=[t['xyz'] for t in s['ranked']],pool=s['pool'],previous=len(s['old']),
                           retained=s['proposed']['index'] in s['old']))
        print(k,choice,[(t['id'],t['report']['material'],t['report']['change'],t['report']['over'],
                         t['report']['unknown'],t['report']['geofail']) for t in (sites[0],sites[-1])])
    write(output,dict(plan=PLAN,structure=str(another) if another else None,commit=commit(),files=files,floors=floors))
    print(digest(output))


def export(folder,output):
    from wifinav_dense_examples import read as graph
    assert not output.exists()
    job,(db,u,h)=receiver(folder)
    _,z=graph(SRC,FIRST)
    tree=cKDTree(z['xyz'][:,::2])
    path=folder/'result'
    report=load(path/'summary.json')
    assert report['job']==job and report['radio']==digest(folder/'plan.json')
    panel={}
    for group in ['map','tasks']:
        doc=load(checked(path/group/f"ap{job['j']}.json",report[group]['sha']))
        assert doc['blocks']==list(h) and doc['job']==job
        rows=[]
        for i,r in doc['rows'].items():
            a,b=r['base'],r['alt']
            p=z['p'] if group=='map' else np.vstack((z['p'],r['local']))
            def line(v):
                assert v==evaluate(p,v['line'],tree,db,u)
                return dict(profile(v,p,tree,db,u),exposed=v['exposed'])
            rows.append(dict(id=int(i),kind=r['kind'],base=line(a),alt=line(b) if b else None,
                             category=r.get('category'),material=r['material']))
        panel[group]=rows
    write(output,dict(meta=report,sha=digest(path/'summary.json'),db=pack(db.astype('<f4')),
                      unknown=pack(u.astype('u1')),panel=panel))
    print(digest(output))


if __name__=='__main__':
    {'audit':audit,'export':export}[sys.argv[1]](*map(Path,sys.argv[2:]))
