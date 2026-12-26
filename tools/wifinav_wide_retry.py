"""Exhaustively branch on pairs of crossing edges, leaving any unresolved case flagged."""
import argparse
from collections import Counter
import heapq
import json
import os
from pathlib import Path
import numpy as np

from wifinav_wide_routes import checked_floor, navigation, cuts, task, library, publish, digest
from wifinav_wide_verify import reverse_check


def crossing(line, points):
    """Return two incompatible non-adjacent edges; every simple path omits one."""
    xy=points[line][:,::2]
    a,b=xy[:-1],xy[1:]
    i,j=np.triu_indices(len(a),2)
    keep=np.all((np.maximum(a,b)[i]>=np.minimum(a,b)[j])&
                (np.maximum(a,b)[j]>=np.minimum(a,b)[i]),axis=1)
    i,j=i[keep],j[keep]
    def side(u,v):
        x,y=(b[u]-a[u]).T
        dx,dy=(v-a[u]).T
        return x*dy-y*dx
    cut=np.flatnonzero((side(i,a[j])*side(i,b[j])<=0)&(side(j,a[i])*side(j,b[i])<=0))
    if len(cut):
        return [tuple(sorted((line[k],line[k+1]))) for k in (i[cut[0]],j[cut[0]])]
    return []


def solve(ctx, tid, code, row, budget, limit):
    p,e,tasks,blocks,tree,gains,valid,lib,legal=ctx
    points=np.vstack([p,tasks[tid][0]])
    todo=[]
    seen=set()
    menu=[tuple(map(int,code.split(',')))]
    def push(bans,record,paths):
        state=record['state']
        if state=='over':
            return
        value=(record.get('alt') or record['base'])['cost']
        heapq.heappush(todo,(value,len(seen),bans,record,paths))
    def attempt(bans):
        check=lambda i,j,pts: (i,j) not in bans and legal(i,j,pts)
        result=task((p,e,blocks),tasks[tid],tree,gains,valid,lib,check,budget,menu)
        seen.add(bans)
        rec=result['layouts'][code]
        if rec['base']!=row['layouts'][code]['base']:
            raise ValueError('changed baseline')
        if rec['state']=='budget' or (rec['state']=='loop' and 'alt' not in rec):
            return False
        push(bans,rec,result['paths'])
        return True
    original=row['layouts'][code]
    if original['state']=='loop' and 'alt' in original:
        push(frozenset(),original,row['paths'])
    elif not attempt(frozenset()):
        return None
    while todo:
        _,_,bans,rec,paths=heapq.heappop(todo)
        if rec['state'] in ('change','same'):
            return rec,(paths[rec['path']] if rec['state']=='change' else None),len(seen)
        bad=crossing(paths[rec['path']],points)
        if not bad or len(seen)>=limit:
            return None
        for edge in bad:
            block=bans|frozenset([edge])
            if block not in seen and not attempt(block):
                return None
    if original['base']['peak']<=2+1e-9:
        raise ValueError('lost baseline')
    return dict(base=original['base'],gap=0.,path=-1,masked=bool(original['base']['masked']),
                state='over',strict=False),None,len(seen)


def run(a):
    w=a.out
    f=a.floor+'.json'
    old=w/'solved'/f
    doc=json.loads(old.read_bytes())
    header,inp,tree,data,gains,valid,menu=checked_floor(a)
    if any(doc[k]!=v for k,v in header.items()):
        raise ValueError('source mismatch')
    p,e,tasks=data
    check=navigation(a.floor,inp,p)
    if a.action=='fix':
        case=doc['tasks'][a.tid]
        assert case['layouts'][a.code]['state'] in ('budget','loop')
        ctx=p,e,tasks,cuts(p,e,tree),tree,gains,valid,library(w/'search.so'),check
        result=solve(ctx,a.tid,a.code,case,a.budget,a.limit)
        if not result:
            print('unresolved',a.floor,a.tid,a.code)
            return
        rec,path,steps=result
        publish(w/'repairs'/a.floor/(a.tid+'_'+a.code+'.json'),dict(record=rec,path=path,steps=steps,
                source=digest(old),code=a.code,tid=a.tid,budget=a.budget))
        print('resolved',a.floor,a.tid,a.code,steps,rec['state'],rec['strict'])
        return
    proof=w/'checks'/f
    original=digest(old)
    if json.loads(proof.read_bytes())['solved_sha']!=original:
        raise ValueError('unverified original')
    applied=[]
    for change in sorted((w/'repairs'/a.floor).glob('*.json')):
        patch=json.loads(change.read_text())
        code=patch['code']
        row=doc['tasks'][patch['tid']]
        rec=patch['record']
        if patch['source']!=original or row['layouts'][code]['state'] not in ('loop','budget'):
            raise ValueError('unexpected source')
        if patch['path'] is not None:
            if patch['path'] not in row['paths']:
                row['paths'].append(patch['path'])
            rec['path']=row['paths'].index(patch['path'])
        row['layouts'][code]=rec
        applied.append(change.name)
    if not applied:
        raise ValueError('nothing to merge')
    for row in doc['tasks'].values():
        paths=[]
        for rec in row['layouts'].values():
            if rec['path']>=0:
                route=row['paths'][rec['path']]
                if route not in paths:
                    paths.append(route)
                rec['path']=paths.index(route)
        row['paths']=paths
    doc.update(supplements=applied,initial_sha=original)
    counts,err=reverse_check(doc,data,tree,check,gains,valid,menu)
    stage=w/'revised'
    publish(stage/'solved'/f,doc)
    publish(stage/'checks'/f,dict(counts=counts,max_error=err,solved_sha=digest(stage/'solved'/f)))
    for directory in ('checks','solved'):
        target=w/'initial'/directory/f
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():
            raise FileExistsError(target)
        os.rename(w/directory/f,target)
    os.rename(stage/'solved'/f,old)
    os.rename(stage/'checks'/f,proof)
    print('verified',a.floor,len(applied),counts,err)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('quality','graph','out'):
        p.add_argument(name,type=Path)
    p.add_argument('action',choices=('fix','merge'))
    p.add_argument('floor')
    p.add_argument('tid',nargs='?')
    p.add_argument('code',nargs='?')
    p.add_argument('--budget',type=int,default=10000000)
    p.add_argument('--limit',type=int,default=24)
    run(p.parse_args())
