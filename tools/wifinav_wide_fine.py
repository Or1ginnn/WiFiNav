"""Assemble exact 2 cm fields for proposals, retaining every original A/B/C grid."""
import argparse
from functools import lru_cache
import json
import multiprocessing
from pathlib import Path
import time
import numpy as np

from wifinav_physical_fields import source, surfaces, publish, checked, sha, load
from wifinav_wide_fields import expand, calc

PIN='010dac53059691a991cdab8b458691c68f47b12fecd71eadb5d494dc263f141d'
BLOCK=20480


@lru_cache(maxsize=1)
def prepare(q,w,key):
    old,quality,records=source(q)
    r=records[key]
    chosen=load(w/'choice'/(key+'.json'))
    sites=chosen['sites']
    if (sites!=expand(r,quality['decisions'][key]['usable_sites']) or sites[:3]!=old['sites'][key]
            or sha(w/'screen'/(key+'.npz'))!=chosen['screen_sha']):
        raise ValueError('invalid menu')
    scene,tags,convert,_,files=surfaces(q,key.split('.')[0])
    if files!=r['files']:
        raise ValueError('geometry drift')
    rx=convert(np.load(checked(Path(r['grid']),r['sha'])),.6)
    tx=convert([r['sites'][i] for i in sites],1.6)
    return scene,tags,tx,rx,sites,r['sha']


@lru_cache(maxsize=1)
def backend(q,w,key):
    from wifinav_wide_embree import Native
    s,t,*_=prepare(q,w,key)
    return Native(w/'embree.so',s,t,threads=1)


def one(args):
    q,w,key,i,a,b,native=args
    file=w/('native' if native else 'parts')/f'{key}.{i}.{a}.npz'
    if not file.exists():
        s,t,tx,rx,sites,pin=prepare(q,w,key)
        if native:
            fn=backend(q,w,key).gains
            v=np.concatenate([fn(tx[i],rx[j:min(b,j+5120)]) for j in range(a,b,5120)])
        else:
            v=calc(s,t,tx[i],rx[a:b],192)
        publish(file,values=v,site=sites[i],pin=pin,probes=192,start=a)
    return key,b-a


def assemble(q,previous,w,k,old,native):
    choice=load(w/'choice'/(k+'.json'))
    _,_,records=source(q)
    r=records[k]
    sites=choice['sites']
    path=checked(previous/'fields'/(k+'.npz'),old['floors'][k]['sha'])
    used=choice['used']
    g=np.full((len(sites),r['n']),np.nan)
    with np.load(path) as z:
        if z['sites'].tolist()!=sites[:3] or str(z['grid_sha'])!=r['sha'] or z['probes']!=192:
            raise ValueError('original grid')
        g[:3]=z['gains']
        valid=z['valid']
    ref=g[:3].copy()
    for i in used:
        if not native and i<3:
            continue
        for a in range(0,r['n'],BLOCK):
            with np.load(w/('native' if native else 'parts')/f'{k}.{i}.{a}.npz') as z:
                if (str(z['site'])!=sites[i] or str(z['pin'])!=r['sha'] or int(z['probes'])!=192
                        or int(z['start'])!=a or z['values'].shape!=(min(BLOCK,r['n']-a),)):
                    raise ValueError('stale fine part')
                g[i,a:a+BLOCK]=z['values']
    if not np.isfinite(g[used]).all() or sorted({i for c in choice['codes'] for i in c[::2] if i>=0})!=used:
        raise ValueError('layout coverage')
    delta=abs(g[:3]-ref)
    print('reference',k,delta.size,int((delta>0).sum()),float(delta.max()),flush=True)
    if delta.max()>1e-8:
        print('fallback-required',k,flush=True)
        return
    g[:3]=ref
    publish(w/'fine'/(k+'.npz'),sites=sites,gains=g,valid=valid,grid_sha=r['sha'],probes=192,
            codes=np.array(choice['codes'],np.int32),choice_sha=sha(w/'choice'/(k+'.json')))


def main(q,previous,w,workers,native):
    tic=time.monotonic()
    old=load(checked(previous/'manifest.json',PIN))
    _,_,records=source(q)
    (w/('native' if native else 'parts')).mkdir(exist_ok=True)
    (w/'fine').mkdir(exist_ok=True)
    jobs=[]
    remain={}
    # Start a small sanity case, followed by the largest floors to hide solve latency.
    files=sorted((w/'choice').glob('*.json'),key=lambda f:-records[f.stem]['n'])
    keys=[x.stem for x in files]
    keys=keys[-2:]+keys[:-2]
    for k in keys:
        if (w/'fine'/(k+'.npz')).exists():
            continue
        choice=load(w/'choice'/(k+'.json'))
        n=records[k]['n']
        group=[(q,w,k,i,a,min(a+BLOCK,n),native) for i in choice['used'] if native or i>=3 for a in range(0,n,BLOCK)]
        jobs.extend(group)
        remain[k]=len(group)
        if not group:
            assemble(q,previous,w,k,old,native)
    total=sum(b-a for *_,a,b,_ in jobs)
    done=0
    print('start',len(keys),len(jobs),total,workers,flush=True)
    with multiprocessing.get_context('spawn').Pool(workers) as pool:
        for i,(k,n) in enumerate(pool.imap_unordered(one,jobs)):
            remain[k]-=1
            done+=n
            if remain[k]==0:
                assemble(q,previous,w,k,old,native)
                print('complete',k,i+1,done,round(time.monotonic()-tic,2),flush=True)
            elif i%80==0:
                print('progress',k,i+1,done,round(time.monotonic()-tic,2),flush=True)
    if done!=total:
        raise ValueError('unfinished work')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['q','previous','w']:
        p.add_argument(name,type=Path)
    p.add_argument('--workers',type=int,default=48)
    p.add_argument('--native',action='store_true')
    main(**vars(p.parse_args()))
