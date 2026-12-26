"""Plan once at a conservative gain, replay that same route at all test levels.

Only the 520 previously effective pairs are included. Neither layouts nor
shortest paths change. The optimizer prices both paths at the planning offset.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from pathlib import Path
import numpy as np

from wifinav_physical_routes import strict, EPS
from wifinav_wide_routes import checked_floor, navigation, library, code, digest, task, cuts
from wifinav_wide_verify import readings, reverse_check
from wifinav_spatial import pieces
from wifinav_recovery import peak
from wifinav_joint_sensitivity import TASKS, BIASES


def evaluate(path, tree, gains, layout):
    xyz, idx, distance = pieces(path, tree)
    db,_ = readings(gains,idx,layout)
    result=[]
    for bias in BIASES:
        weak = db+bias < -75
        result.append(dict(peak=peak(xyz,weak,distance), exposed=float(distance[weak].sum())))
    return result


def solve(job):
    q,c,w,key,rows,folder = job
    header,inp,tree,data,gains,valid,menu=checked_floor(
        argparse.Namespace(quality=q,graph=c,out=w,floor=key))
    p,e,tasks=data
    check=navigation(key,inp,p)
    blocks=cuts(p,e,tree)
    lib=library(w/'search.so')
    if len(lib.solve_path.argtypes)!=8:
        raise ValueError('wrong solver')
    summary={}
    for margin in (2,4):
        shifted=gains-margin
        for row in rows:
            tid=row['task'].split(':')[1]
            layout=[]
            for pair in row['assigned'].split('+'):
                site,power=pair.split('@')
                layout.extend([header['sites'].index(site),int(power)])
            if len(layout)==2:
                layout.extend([-1,0])
            layout=tuple(layout)
            if layout not in menu:
                raise ValueError('unexpected placement')
            u,_,base=tasks[tid]
            pts=np.vstack([p,u])
            result=task((p,e,blocks),tasks[tid],tree,shifted,valid,lib,check,2500000,[layout])
            rec=result['layouts'][code(layout)]
            _,err=reverse_check(dict(tasks={tid:result}), (p,e,{tid:tasks[tid]}),tree,check,
                                shifted,valid,[layout])
            item=dict(state=rec['state'],masked=rec['masked'],gap=rec['gap'],
                      err=err, strict=[False]*5,rescue=[False]*5)
            if rec['state'] in ('change','same'):
                path=result['paths'][rec['path']] if rec['state']=='change' else base.tolist()
                short=evaluate(pts[base],tree,gains,layout)
                alt=evaluate(pts[path],tree,gains,layout)
                good=[bool(not rec['masked'] and strict(a,b,rec['gap'])) for a,b in zip(short,alt)]
                if good[BIASES.index(-margin)]!=rec['strict']:
                    raise ValueError('reference drift')
                item.update(strict=good,rescue=[ok and a['peak']>2+EPS for ok,a in zip(good,short)],
                            shortest=short,alternative=alt,ids=path)
            summary.setdefault(row['task'],{})[str(margin)]=item
    with (folder/(key+'.json')).open('x') as f:
        json.dump(summary,f,allow_nan=False)
    print(key,len(summary),flush=True)
    return summary


def main(q,c,w,folder,stress,workers):
    source=w/'report/tasks.csv'
    if digest(source)!=TASKS:
        raise ValueError('bad task hash')
    test=json.loads(stress.read_bytes())
    if test['tasks_sha']!=TASKS or [x['bias_db'] for x in test['counts']]!=list(BIASES):
        raise ValueError('wrong comparison')
    groups=defaultdict(list)
    with source.open() as f:
        for row in csv.DictReader(f):
            if row['wide_both_frozen3']=='1':
                groups[row['task'].split(':')[0]].append(row)
    folder.mkdir(parents=True,exist_ok=True)
    keys=sorted(groups,key=lambda k:-(c/(k+'.npz')).stat().st_size)
    data={}
    with ProcessPoolExecutor(workers) as pool:
        for rows in pool.map(solve,[(q,c,w,k,groups[k],folder) for k in keys]):
            data.update(rows)
    if len(data)!=520:
        raise ValueError('incomplete')
    stats={}
    for margin in (2,4):
        details=[v[str(margin)] for v in data.values()]
        bounds=[i for i,b in enumerate(BIASES) if abs(b)<=margin]
        old={k for k in data if all(test['rows'][k]['values'][i]['effective'] for i in bounds)}
        new={k for k in data if all(data[k][str(margin)]['strict'][i] for i in bounds)}
        if len(old)!={2:167,4:71}[margin]:
            raise ValueError('baseline from sensitivity')
        stats[margin]=dict(states=Counter(t['state'] for t in details),
            masked=sum(t['masked'] for t in details), max_error=max(t['err'] for t in details),
            all_offsets=len(new), original=len(old), newly_robust=len(new-old), lost=len(old-new),
            union=len(new|old), all_rescued=sum(all(t['rescue'][i] for i in bounds) for t in details),
            effective_per_offset=np.sum([t['strict'] for t in details],axis=0).tolist(),
            rescue_per_offset=np.sum([t['rescue'] for t in details],axis=0).tolist())
    print(stats)
    with (folder/'margin.json').open('x') as f:
        json.dump(dict(biases=BIASES, tasks_sha=TASKS, stress_sha=digest(stress), stats=stats,
                       rows=data), f,allow_nan=False)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['q','c','w','folder','stress']:
        p.add_argument(name,type=Path)
    p.add_argument('--workers',type=int,default=16)
    main(**vars(p.parse_args()))
