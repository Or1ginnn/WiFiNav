"""Capped AP search on frozen pilot rows. Only reference geometry and RSSI enter ranking."""
import argparse
from collections import defaultdict
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np

from wifinav_ap_extend import DRIVER, LOCKED, OLD_DRIVER, PILOT_VERSION, PILOT_VIEW
import wifinav_task_ap as trial
from wifinav_task_ap_assignment import location
from wifinav_task_ap_local_check import same_field
import wifinav_task_ap_radio_rank as rank
from wifinav_task_ap_retry import FULL, FULL_PICK, PILOT, PILOT_SOLVED
from wifinav_grid2 import checked, commit, digest, load, require, validate, write
from wifinav_position import sources
from wifinav_through import recover, tiny

CODE = Path(__file__)
PARENT, STEM = rank.PARENT, rank.STEM
RUNS = (*rank.RUNS,
    (PARENT/(STEM+'radio_rank02')/'screen','50aca11bfb86e67919364af1cd76628000ca11825d439b3c8f8fdb33c0dbc5f2'),
    (PARENT/(STEM+'radio_conflict01')/'screen','05346ccd73812caf3383c28cd910968f69b3c926f205338b39b9912bfe508830'),
    (PARENT/(STEM+'last01')/'screen','0b6887138b8d3a093809fab9d4388bcd89fb62e995b0bb24cd686042bf90d36a'))


def view20():
    src=PARENT/(STEM+'last01')/'review'
    m=load(checked(src/'manifest.json',PILOT_VIEW))
    v=load(checked(src/'view.json',m['view']))
    assert len(v['tasks'])==20 and v['summary']['step']==.05
    return {t['number']:t for t in v['tasks']}


def sites(t,ref,f,blocked,*,legal=None):
    from wifinav_val_complete import BASE as val
    scene,fid=t['floor'].split('.')
    assert ref['pool']==f['pool'] and f['minimum_original_distance_m']==1.3
    pool=load(checked(val/(scene+'.pool.json'),ref['pool']))['floors'][fid]['candidates']
    old=t['options'][0]['site']
    assert old['xyz']==ref['points'][0]['xyz']==pool[old['rank']-1]['xyz']
    rejected={s['rank'] for s in ref['rejected']}
    assert len(pool)==ref['total'] and len(pool)-len(rejected)==ref['passing']
    assert all(s['failed'] and pool[s['rank']-1]['xyz']==s['xyz'] for s in ref['rejected'])
    table={}
    for r,entry in enumerate(pool,1):
        x=entry['xyz']
        d=math.dist(x[::2],old['xyz'][::2])
        if r not in rejected and d>=1.3:
            table.setdefault(location(x),dict(rank=r,xyz=x,failed=[],mode='expanded',distance=d,proxy=0.))
    assert len(table)==f['candidate_count']
    if legal is not None:
        legal.update(table)
    random,=(o['site'] for o in t['options'] if o['arm']=='random')
    table.pop(location(random['xyz']))
    for loc in blocked:
        table.pop(loc,None)
    result=[]
    for s in f['rows'][t['row']]['sites']:
        key=location(s['xyz'])
        if trial.arm_of(s)=='geometry' and key in table:
            result.append(table.pop(key))
    assert len(result)<=3
    while table and len(result)<48:
        def score(key):
            x=table[key]
            if not result:
                return sha256(f"{trial.SEED}/{t['id']}/{x['rank']}".encode()).digest()
            return min(math.dist(y['xyz'][::2],x['xyz'][::2]) for y in result),-x['rank']
        result.append(table.pop(max(table,key=score)))
    return result


def historic(jobs):
    cache={}
    for folder,pin in RUNS:
        m=load(checked(folder/'manifest.json',pin))
        p=load(checked(folder/'plan.json',m['plan']))
        assert p['driver'] in (OLD_DRIVER,DRIVER) and p['code']==digest(Path(trial.radio.__file__))
        assert (p['stage'],p['step'],p['spec'])==('screen',.05,trial.radio.SPEC)
        for j in p['jobs']:
            key=j['key']
            if key not in jobs or key in cache:
                continue
            r=load(checked(folder/'solved'/(key+'.json'),m['files'][key]))
            assert r['job']==j and same_field(jobs[key],j) and r['plan']==m['plan']
            checked(Path(r['source']),r['signal'])
            cache[key]=dict(path=r['source'],sha=r['signal'],dense=True)
    folder=rank.REPLAY/'screen_sparse'
    m=load(checked(folder/'manifest.json',rank.REPLAY_SPARSE))
    c=load(checked(rank.REPLAY/'calibration/manifest.json',rank.REPLAY_CAL))
    assert c['passed'] and c['protocol']==m['protocol']==rank.REPLAY_PROTOCOL
    for key,pin in m['files'].items():
        if key not in jobs or key in cache:
            continue
        r=load(checked(folder/(key+'.json'),pin))
        assert same_field(jobs[key],r['job']) and r['protocol']==m['protocol']
        cache[key]=dict(path=str(folder/(key+'.npz')),sha=r['array'],dense=False,ids=r['ids'])
    return cache


def plan(dest):
    from wifinav_task_ap_candidates import PRE,SITES
    audit=load(checked(PRE/'sites01/sites.json',SITES))['floors']
    inventory=load(checked(FULL/'nominate/nominations.json',FULL_PICK))
    assert inventory['sites']==SITES
    data=view20()
    source=load(checked(PILOT/'screen/manifest.json',PILOT_SOLVED))
    p=load(checked(PILOT/'screen/plan.json',source['plan']))
    orig={j['floor']:j for j in p['jobs'] if j['site']['rank']==j['prior']['rank']}
    probes=load(checked(rank.LOCAL01/'probes.json',rank.PROBES))['floors']
    grid=sources()[0]
    blocked=defaultdict(set)
    for num,r in LOCKED.items():
        t=data[num]
        s=t['options'][t['selected']]['site']
        assert s['rank']==r
        blocked[t['floor']].add(location(s['xyz']))
    jobs,tasks={},{}
    for num,t in data.items():
        if num in LOCKED:
            continue
        k,i=t['floor'],t['row']
        j=orig[k]
        path=checked(PILOT/'screen'/(k+'.npy'),j['rx'])
        line=rank.pack_routes(k,[i],grid[k],path,probes[k])[i][0]
        order=[]
        for site in sites(t,audit[k],inventory['floors'][k],blocked[k]):
            name=k+'.'+str(site['rank'])
            order.append(name)
            job=jobs.setdefault(name,dict(j,key=name,site=site,rows=[]))
            assert job['site']==site
            job['rows'].append(i)
        tasks[str(num)]=dict(id=t['id'],order=order,line=line,xy=t['options'][0]['base']['points'])
        print('freeze',num,k,i,len(order),len(np.unique(line['parts'][1])),flush=True)
    cache=historic(jobs)
    first={x for t in tasks.values() for x in t['order'][:24]}
    assert sum(len(t['order']) for t in tasks.values())==449
    assert sum(len(t['order'][:24]) for t in tasks.values())==301
    print('fields',len(first),'full reuse',sum(cache[x]['dense'] for x in first & cache.keys()),
          'with prior readings',len(first & cache.keys()))
    dest.mkdir()
    write(dest/'pool.json',dict(base=commit(),driver=digest(CODE),view=PILOT_VIEW,
        proposals=FULL_PICK,model_revision=None,tasks=tasks,jobs=jobs,cache=cache,
        calibration=rank.REPLAY_CAL,prior_sparse=rank.REPLAY_SPARSE,spec=trial.radio.SPEC))
    print('pool',digest(dest/'pool.json'))


class Signals:
    """One append-only SQLite cache per frozen pool, retaining original repair arrays."""
    def __init__(self, dest, p, *, rxdir=None):
        self.rxdir = PILOT/'screen' if rxdir is None else rxdir
        self.p,self.dest=p,dest
        self.pin=digest(dest/'pool.json')
        self.conn=sqlite3.connect(str(dest/'blocks.sqlite'), timeout=120)
        self.conn.execute('CREATE TABLE IF NOT EXISTS blocks (name, pool, receipt, sha, data BLOB)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS signal_name ON blocks(name)')
        self.fields={}

    def field(self,key):
        if key in self.fields:
            return self.fields[key]
        job=self.p['jobs'][key]
        xyz=np.load(checked(self.rxdir/(job['floor']+'.npy'),job['rx']))
        db=np.full(len(xyz),np.nan)
        u=np.ones(len(xyz),bool)
        r=self.p['cache'].get(key)
        if r is not None:
            with np.load(checked(Path(r['path']),r['sha'])) as z:
                if r['dense']:
                    assert np.array_equal(z['xyz'],xyz)
                    db[:],u[:]=z['clean'],z['uncertain']
                else:
                    validate(z,len(r['ids']))
                    db[r['ids']],u[r['ids']]=z['clean'],z['uncertain']
        for pin,m,h,raw in self.conn.execute('SELECT pool,receipt,sha,data FROM blocks WHERE name=?',(key,)):
            m=json.loads(m)
            assert pin==self.pin and sha256(raw).hexdigest()==h
            with np.load(io.BytesIO(raw)) as z:
                ix=z['ids']
                assert np.isnan(db[ix]).all() and len(ix)==len(np.unique(ix))
                assert validate(z,len(ix))==m['counts']
                assert all(tiny(v['real'],v['imag']) for v in m['repair'])
                db[ix],u[ix]=z['clean'],z['uncertain']
        self.fields[key]=db,u
        return db,u

    def fill(self, requests, stage):
        from audit_objectnav_ap_receiver import make_scene
        from wifinav_batch2 import grouping
        total=0
        for key,ids in sorted(requests.items()):
            db,u=self.field(key)
            ids=np.unique(ids)
            ids=ids[np.isnan(db[ids])]
            if not len(ids):
                continue
            total+=len(ids)
            job=self.p['jobs'][key]
            g,fid,xyz=trial.inputs(self.rxdir,job,self.grid)
            start=monotonic()
            with TemporaryDirectory(dir=self.dest) as tmp, grouping('pair'):
                world,structure=make_scene(g,Path(tmp))
                for i in range(0,len(ids),1024):
                    ix=ids[i:i+1024]
                    proof=[]
                    with recover(proof):
                        data,stats=trial.compute(world,g,fid,xyz[ix])
                    counts=validate(data,len(ix))
                    assert all(tiny(v['real'],v['imag']) for v in proof)
                    meta=dict(stage=stage,gpu=os.environ['CUDA_VISIBLE_DEVICES'],counts=counts,
                              repair=proof,stats=stats,points=len(ix),seconds=monotonic()-start)
                    f=io.BytesIO()
                    np.savez_compressed(f,ids=ix,**data)
                    raw=f.getvalue()
                    with self.conn:
                        self.conn.execute('INSERT INTO blocks VALUES (?,?,?,?,?)',
                            (key,self.pin,json.dumps(meta),sha256(raw).hexdigest(),raw))
                    db[ix],u[ix]=data['clean'],data['uncertain']
                del world,structure
            print(stage,key,len(ids),round(monotonic()-start,2),flush=True)
        print(stage,'new points',total,flush=True)


def strip(xy,xyz):
    xy=np.asarray(xy)
    s=np.r_[0.,np.linalg.norm(np.diff(xy,axis=0),axis=1).cumsum()]
    assert s[-1]>0
    pts=np.linspace(0,s[-1],int(np.ceil(s[-1]/.05))+1)
    def at(t):
        return np.column_stack([np.interp(t,s,v) for v in xy.T])
    vec=at(pts+.1)-at(pts-.1)
    normal=vec[:,::-1]*[-1,1]/np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1.e-9)
    coords=at(pts)[:,None,:]+normal[:,None,:]*np.arange(-12,13)[None,:,None]*.05
    org=xyz[:,::2].min(axis=0)
    cells=np.rint((xyz[:,::2]-org)/.05).astype(int)
    assert np.allclose(cells*.05+org,xyz[:,::2],rtol=0,atol=1e-6)
    lookup={tuple(v):j for j,v in enumerate(cells)}
    indices=np.rint((coords-org)/.05).astype(int)
    ids=np.array([[lookup.get(tuple(v),-1) for v in row] for row in indices])
    return ids,float(pts[1])



def proxy(grid,ds):
    # Two min-cost DPs on a strip. Progress one sample, change lateral offset by 0 or 5 cm.
    # Columns: nested region |offset|<=15 cm and full |offset|<=60 cm.
    m=grid.shape[1]//2
    prev=np.full((2,grid.shape[1]),np.inf)
    prev[:,m]=0.
    diagonal=math.hypot(ds,.05)
    for a,b in zip(grid,grid[1:]):
        cur=prev+(a+b)*(ds*.5)
        cur[:,1:]=np.minimum(cur[:,1:],prev[:,:-1]+(a[:-1]+b[1:])*(diagonal*.5))
        cur[:,:-1]=np.minimum(cur[:,:-1],prev[:,1:]+(a[1:]+b[:-1])*(diagonal*.5))
        cur[0,:m-3]=np.inf
        cur[0,m+4:]=np.inf
        prev=cur
    inner,outer=prev[:,m]
    assert outer<=inner+1e-8
    return None if not np.isfinite(inner) else max(0.,float(inner-outer))



def select(scores):
    ranked=sorted(scores,key=lambda k:-scores[k]['lower'])
    top=ranked[:4]
    best=max(top,key=lambda k:scores[k].get('contrast') or 0.)
    second=best if best!=ranked[0] and (scores[best].get('contrast') or 0.)>1e-7 else ranked[1]
    return dict(line=ranked[:2],hybrid=[ranked[0],second],top=top)


def run(dest):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize

    p=load(dest/'pool.json')
    assert p['base']==commit() and p['driver']==digest(CODE) and p['spec']==trial.radio.SPEC
    assert os.environ['CUDA_VISIBLE_DEVICES'] and ',' not in os.environ['CUDA_VISIBLE_DEVICES']
    initialize()
    cache=Signals(dest,p)
    cache.grid=sources()[0]
    tasks=p['tasks']
    strips={}
    for num,t in tasks.items():
        j=p['jobs'][t['order'][0]]
        xyz=np.load(checked(PILOT/'screen'/(j['floor']+'.npy'),j['rx']))
        strips[num]=strip(t['xy'],xyz)
    scores={n:{} for n in tasks}
    extra=set()
    for rd in [1,2]:
        orders={n:t['order'][:48 if n in extra else 24] for n,t in tasks.items()}
        requests=defaultdict(list)
        for n,keys in orders.items():
            for k in keys:
                requests[k].extend(tasks[n]['line']['parts'][1])
        cache.fill(requests,f'line{rd}')
        side=defaultdict(list)
        for n,keys in orders.items():
            _,ix,d=map(np.asarray,tasks[n]['line']['parts'])
            for k in keys:
                db,u=cache.field(k)
                assert np.isfinite(db[ix]).all()
                weak=db[ix]<-75
                unclear=u[ix] | (abs(db[ix]+75)<=rank.NEAR_DB)
                scores[n][k]=dict(lower=float(d@(weak & ~unclear)),upper=float(d@(weak | unclear)))
            ids,ds=strips[n]
            for k in select(scores[n])['top']:
                side[k].extend(ids[ids>=0].tolist())
        write(dest/f'line{rd}.json',dict(pool=cache.pin,scores=scores))
        cache.fill(side,f'side{rd}')
        picks={}
        owners=defaultdict(list)
        for n,rows in scores.items():
            ids,ds=strips[n]
            for k in select(rows)['top']:
                db,u=cache.field(k)
                assert np.isfinite(db[ids[ids>=0]]).all()
                cost=1.+(db<-75)+np.clip((-75.-db)/10.,0.,1.)
                ok=(ids>=0)&~u[ids]&(np.abs(db[ids]+75.)>rank.NEAR_DB)
                rows[k]['contrast']=proxy(np.where(ok,cost[ids],np.inf),ds)
            picks[n]=select(rows)
            for k in picks[n]['hybrid']:
                owners[k].append(n)
        write(dest/f'rank{rd}.json',dict(pool=cache.pin,picks=picks,scores=scores,extra=sorted(extra)))
        print('picks',rd,picks,flush=True)
        if rd==1:
            for n,rows in scores.items():
                if (sum(r['upper']>=.5 for r in rows.values())<2 or
                    not any((r.get('contrast') or 0.)>1e-7 for r in rows.values()) or
                    any(len(owners[k])>1 for k in picks[n]['hybrid'])) and len(tasks[n]['order'])>24:
                    extra.add(n)
            print('expand',sorted(extra))
    cache.conn.close()
    print('finished',digest(dest/'rank2.json'))


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('mode',choices=['plan','run'])
    cli.add_argument('batch',type=Path)
    args=cli.parse_args()
    require(__debug__ and args.batch.resolve().parent==PARENT,'wrong diagnostics root')
    require(commit()==PILOT_VERSION and digest(trial.CODE)==DRIVER,'wrong driver')
    (plan if args.mode=='plan' else run)(args.batch.resolve()/'sparse')
