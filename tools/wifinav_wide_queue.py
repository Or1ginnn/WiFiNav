"""Process completed field files in decreasing order of floor size. CPU only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import time

from wifinav_wide_routes import publish


def partition(k):
    return {'HY1NcmCgn3n.L1':10,'mv2HUxq3B53.L1':5,'eF36g7L6Z9M.L2':3,
            'yr17PDCnDDW.L1':2,'BAbdmeyTvMZ.L1':3,'Dd4bFSTQ8gi.L1':2}.get(k,1)


def merge(w,k,n):
    if n==1 or (w/'solved'/(k+'.json')).exists():
        return
    tasks={}
    header=None
    for j in range(n):
        doc=json.loads((w/'shards'/f'{k}.{n}.{j}.json').read_bytes())
        part=doc.pop('tasks')
        if (header is not None and doc!=header) or set(tasks)&set(part):
            raise ValueError('inconsistent shards')
        tasks.update(part)
        header=doc
    if set(tasks)!=set(json.loads((w/'choice'/(k+'.json')).read_bytes())['ids']):
        raise ValueError('missing tasks')
    publish(w/'solved'/(k+'.json'),dict(header,tasks=tasks))


def run(q,c,w,workers,wait):
    start=time.monotonic()
    def work(k,phase,j=0):
        n=partition(k)
        cmd=[sys.executable,Path(__file__).with_name('wifinav_wide_'+phase+'.py'),q,c,w,k]
        if phase=='routes':
            cmd+=['--part',str(j),'--parts',str(n)]
            if n>1 and (w/'shards'/f'{k}.{n}.{j}.json').exists():
                return
        else:
            merge(w,k,n)
        with (w/'logs'/f'{k}.{phase}.{j}.log').open('a') as stream:
            subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,check=True)
    keys=set(json.loads((w/'inventory.json').read_bytes())['floors'])
    seen=set()
    active={}
    with ThreadPoolExecutor(workers) as pool:
        while len(seen)<len(keys) or active:
            for k,(phase,tasks) in list(active.items()):
                if not all(t.done() for t in tasks):
                    continue
                for t in tasks:
                    t.result()
                if phase=='routes':
                    active[k]=('verify',[pool.submit(work,k,'verify')])
                else:
                    active.pop(k)
                print(phase,k,len(seen)-len(active),round(time.monotonic()-start,2),flush=True)
            for k in sorted(keys-seen,key=lambda k:(-partition(k),k)):
                if not (w/'fine'/(k+'.npz')).exists():
                    continue
                if (w/'checks'/(k+'.json')).exists():
                    seen.add(k)
                    continue
                if (w/'solved'/(k+'.json')).exists():
                    active[k]=('verify',[pool.submit(work,k,'verify')])
                else:
                    active[k]=('routes',[pool.submit(work,k,'routes',j) for j in range(partition(k))])
                seen.add(k)
            if time.monotonic()-start>wait and len(seen)<len(keys):
                raise TimeoutError(sorted(keys-seen))
            time.sleep(1)
    print('complete',len(keys),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('q','c','w'):
        p.add_argument(key,type=Path)
    p.add_argument('--workers',type=int,default=22)
    p.add_argument('--wait',type=int,default=1800)
    run(**vars(p.parse_args()))
