"""Systematic power-offset stress test on both frozen routes.

Shift all AP powers together. AP rankings, 3 dB hysteresis, serving sequence,
geometry and the 5 cm recovery rule are fixed. No re-planning or probabilistic
error model. A missing alternative at baseline stays unavailable.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from pathlib import Path
import numpy as np

from wifinav_physical_routes import EPS, strict
from wifinav_recovery import peak
from wifinav_spatial import pieces
from wifinav_wide_routes import checked_floor, code, digest
from wifinav_wide_verify import readings, reprice

BIASES = (-4, -2, 0, 2, 4)
TASKS = '474a711565779cb3eae2a2a12501936fc809995cb6b532bab9bd53e4613aaac4'


def replay(path, tree, gains, valid, layout, expected):
    parts = pieces(path, tree)
    if reprice(parts, layout, gains, valid, expected) > 1e-8:
        raise ValueError('route replay drift')
    pos, idx, dist = parts
    signal, _ = readings(gains, idx, layout)
    result = {}
    for bias in BIASES:
        weak = signal+bias < -75.
        result[bias] = dict(peak=peak(pos,weak,dist), exposed=float(dist[weak].sum()))
    return result


def floor(job):
    q, c, w, key, rows = job
    header, _, tree, data, gains, valid, _ = checked_floor(
        argparse.Namespace(floor=key, quality=q, graph=c, out=w))
    saved = w/'solved'/(key+'.json')
    check = json.loads((w/'checks'/(key+'.json')).read_bytes())
    solved = json.loads(saved.read_bytes())
    if digest(saved)!=check['solved_sha'] or any(solved[k]!=v for k,v in header.items()):
        raise ValueError('unverified solve')
    for_tid = {}
    for row in rows:
        tid = row['task'].split(':')[1]
        layout = []
        for pair in row['assigned'].split('+'):
            site,power = pair.split('@')
            layout.extend([header['sites'].index(site),int(power)])
        if len(layout)==2:
            layout.extend([-1,0])
        task = solved['tasks'][tid]
        rec = task['layouts'][code(layout)]
        u,_,base = data[2][tid]
        pts = np.vstack([data[0],u])
        if (base.tolist()!=task['base_ids'] or rec['state']!=row['state']
                or rec['state'] not in ('over','change','same')):
            raise ValueError('route mismatch')
        a = replay(pts[base], tree, gains, valid, layout, rec['base'])
        b = None
        if rec['state']=='same':
            b = a
        if rec['state']=='change':
            b = replay(pts[task['paths'][rec['path']]],tree,gains,valid,layout,rec['alt'])
        values = []
        for bias in BIASES:
            ok = bool(b and not rec['masked'] and strict(a[bias],b[bias],rec['gap']))
            over = a[bias]['peak'] > 2+EPS
            rescued = ok and over
            if bias==0 and (ok!=bool(int(row['wide_both_frozen3'])) or ok!=rec['strict']
                            or rescued!=bool(int(row['assigned_rescue']))):
                raise ValueError(row['task'])
            values.append(dict(effective=ok,rescued=rescued,short_over=over,
                               alt_over=bool(b and b[bias]['peak']>2+EPS)))
        for_tid[row['task']] = dict(state=row['state'], values=values)
    return for_tid


def run(q,c,w,out,workers):
    source=w/'report/tasks.csv'
    if digest(source)!=TASKS:
        raise ValueError('unrecognized assignment')
    groups=defaultdict(list)
    with source.open() as f:
        for row in csv.DictReader(f):
            groups[row['task'].split(':')[0]].append(row)
    tasks={}
    with ProcessPoolExecutor(workers) as pool:
        for result in pool.map(floor,[(q,c,w,key,rows) for key,rows in groups.items()]):
            tasks.update(result)
    baseline=Counter(t['state'] for t in tasks.values())
    if baseline!=dict(over=55,change=749,same=140):
        raise ValueError(baseline)
    counts=[]
    for i,bias in enumerate(BIASES):
        k=Counter()
        for t in tasks.values():
            now=t['values'][i]
            ref=t['values'][2]
            k.update(now)
            k.update(retained=now['effective'] and ref['effective'],
                     retained_rescue=now['rescued'] and ref['rescued'],
                     original_rescue_short_over=now['short_over'] and ref['rescued'],
                     original_rescue_both_over=now['short_over'] and now['alt_over'] and ref['rescued'],
                     original_rescue_still_effective=now['effective'] and ref['rescued'],
                     original_effective_alt_over=now['alt_over'] and ref['effective'],
                     new=now['effective'] and not ref['effective'])
        counts.append(dict(k,bias_db=bias))
    summary=dict(tasks=len(tasks),baseline=baseline,counts=counts,
                 all_effective=sum(all(v['effective'] for v in t['values']) for t in tasks.values()),
                 all_rescued=sum(all(v['rescued'] for v in t['values']) for t in tasks.values()),
                 tasks_sha=TASKS,scope='Common systematic offsets, frozen routes and serving APs. No re-planning or probability estimate.')
    print(json.dumps(summary,indent=2))
    with out.open('x') as f:
        json.dump(dict(summary,rows=tasks),f,allow_nan=False,sort_keys=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['q','c','w','out']:
        p.add_argument(name,type=Path)
    p.add_argument('--workers',type=int,default=8)
    run(**vars(p.parse_args()))
