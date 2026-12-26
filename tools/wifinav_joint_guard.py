"""Offline sensitivity diagnostic. Keep the baseline when both nominal and weaker pass.

No positive-offset labels enter the choice. A replacement must meet all negative
and nominal checks in the tested range. Evaluate +2 and +4 only after choosing.
"""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

BIASES = (-4, -2, 0, 2, 4)


def choose(original,proposal,margin):
    if margin not in (2,4) or len(original)!=len(BIASES) or len(proposal)!=len(BIASES):
        raise ValueError('offset grid')
    if not original[BIASES.index(0)]:
        raise ValueError('expected an originally effective task')
    check=[i for i,b in enumerate(BIASES) if -margin<=b<=0]
    return not all(original[i] for i in check) and all(proposal[i] for i in check)


def run(q,c,w,stress,margin,out):
    from wifinav_wide_routes import checked_floor, digest
    from wifinav_joint_sensitivity import TASKS, BIASES as reference
    if reference!=BIASES:
        raise ValueError('unexpected offsets')
    s=json.loads(stress.read_bytes())
    m=json.loads(margin.read_bytes())
    if (digest(w/'report/tasks.csv')!=TASKS or m['tasks_sha']!=TASKS or s['tasks_sha']!=TASKS
            or digest(stress)!=m['stress_sha'] or m['biases']!=list(BIASES)
            or list(BIASES)!=[d['bias_db'] for d in s['counts']]):
        raise ValueError('unmatched inputs')
    floors=defaultdict(list)
    with (w/'report/tasks.csv').open() as f:
        for row in csv.DictReader(f):
            if row['wide_both_frozen3']=='1':
                floors[row['task'].split(':')[0]].append(row)
    results={2:[],4:[]}
    for key,rows in sorted(floors.items()):
        _,_,_,data,_,_,_=checked_floor(argparse.Namespace(quality=q,graph=c,out=w,floor=key))
        p,_,tasks=data
        for r in rows:
            k=r['task']
            base=[x['effective'] for x in s['rows'][k]['values']]
            for db in results:
                item=m['rows'][k][str(db)]
                use=choose(base,item['strict'],db)
                delta=0.
                if use:
                    u,_,b=tasks[k.split(':')[1]]
                    pts=np.vstack((p,u))
                    ids=item['ids']
                    if ids[0]!=b[0] or ids[-1]!=b[-1]:
                        raise ValueError('endpoints')
                    delta=float(np.linalg.norm(np.diff(pts[ids],axis=0),axis=1).sum())-float(r['optimal_length'])
                results[db].append(dict(task=k,selected=use,extra_m=delta,
                                        effective=item['strict'] if use else base))
    report={}
    for db,rows in results.items():
        table=np.array([r['effective'] for r in rows],bool)
        if table.shape!=(520,5) or not table[:,2].all():
            raise ValueError('cohort')
        extra=np.array([r['extra_m'] for r in rows if r['selected']])
        report[db]=dict(changed=len(extra),by_offset=table.sum(0).tolist(),
                        all3=int(table[:,1:4].all(1).sum()),all5=int(table.all(1).sum()),
                        median_extra_m=float(np.median(extra)),p95_extra_m=float(np.percentile(extra,95)),
                        mean_extra_m=float(extra.mean()))
    print(report)
    with out.open('x') as f:
        json.dump(dict(biases=BIASES,summary=report,rows=results),f,allow_nan=False)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('q','c','w','stress','margin','out'):
        p.add_argument(name,type=Path)
    run(**vars(p.parse_args()))
