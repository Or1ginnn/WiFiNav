"""Recompute every promoted field with the original Python/Mitsuba backend on flagged floors."""
import argparse
import multiprocessing
from pathlib import Path
import time
from wifinav_wide_fine import PIN, BLOCK, assemble, one, source, checked, load


def run(q,previous,w,workers,keys):
    tic=time.monotonic()
    old=load(checked(previous/'manifest.json',PIN))
    _,_,records=source(q)
    jobs=[]
    remaining={}
    (w/'parts').mkdir(exist_ok=True)
    for key in keys:
        if (w/'fine'/(key+'.npz')).exists():
            raise FileExistsError(key)
        choice=load(w/'choice'/(key+'.json'))
        n=records[key]['n']
        group=[(q,w,key,i,j,min(n,j+BLOCK),False) for i in choice['used'] if i>=3 for j in range(0,n,BLOCK)]
        jobs.extend(group)
        remaining[key]=len(group)
        if not group:
            assemble(q,previous,w,key,old,False)
    total=sum(b-a for *_,a,b,_ in jobs)
    print('start',keys,len(jobs),total,flush=True)
    done=0
    with multiprocessing.get_context('spawn').Pool(workers) as pool:
        for i,(k,n) in enumerate(pool.imap_unordered(one,jobs)):
            remaining[k]-=1
            done+=n
            if not remaining[k]:
                assemble(q,previous,w,k,old,False)
                print('complete',k,done,round(time.monotonic()-tic,2),flush=True)
            elif i%30==0:
                print('progress',i,done,round(time.monotonic()-tic,2),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['q','previous','w']:
        p.add_argument(name,type=Path)
    p.add_argument('--workers',type=int,default=24)
    p.add_argument('keys',nargs='+')
    run(**vars(p.parse_args()))
