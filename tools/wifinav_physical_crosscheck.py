"""Stratified single-AP cross-check using the original AP47 Python optimizer.

Select one case per (floor, layout) for all nine single-AP configurations.
Prefer rare strict changes and rotate the preferred verdict otherwise.
Only compare well-defined, unmasked results. This is a solver consistency
check, not a sample from which to estimate the hit rate.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import time

import numpy as np

from wifinav_grid2 import checked, digest
from wifinav_position import BASE, evaluator, scene, sources, tasks
from wifinav_swap_compare import PRE, SEGMENTS, old
from wifinav_task_ap_retry import metrics
from wifinav_trade import TIE


FLOORS = ('MHPLjHsuG27.L2','mL8ThkuaVTM.L3','mL8ThkuaVTM.L1','bCPU9suPUw9.L1',
          'bCPU9suPUw9.L3','DYehNKdT76V.L2','qyAac8rV8Zk.L1','mL8ThkuaVTM.L2','MHPLjHsuG27.L1')
SWEEP = 'ca7e12ddd9c357b9bef030cfdca0d3db64e3b3a3192c2e711a5db9ee808ebdd4'


def select(record, index):
    groups = ['over','change','same']
    for site in range(3):
        for j, power in enumerate((9,15,21)):
            code = '00'*site + f'{power:02d}' + '00'*(2-site)
            target = groups[(index+site+j)%3]
            candidates = []
            for i,t in record['tasks'].items():
                r = t['layouts'][code]
                if r['state'] in groups and not r['masked']:
                    # Prioritize constrained cases when possible.
                    candidates.append((not r['strict'], r['state']!=target, r.get('mode',0) not in (1,2),
                                       not r['base']['exposed'], int(i)))
            if not candidates:
                raise ValueError('missing unmasked test case')
            row = str(min(candidates)[-1])
            yield row,site,power,code


def check(job):
    solved, fields, key, index = job
    start = time.monotonic()
    source = solved/(key+'.json')
    record = json.loads(source.read_bytes())
    grid = sources()[0][key]
    prior = old(key)
    g, finder, mesh = scene(grid)
    fid = key.split('.')[1]
    y, tol = g['floors'][fid]['y'], g['config']['floor_tolerance_m']
    if mesh != prior['mesh'] or record['key'] != key or record['source'] != SWEEP:
        raise ValueError('source mismatch')
    with np.load(checked(PRE/'base01'/(key+'.npz'), prior['graph'])) as z:
        nodes, edges = z['p'], z['edges']
    xyz = np.load(checked(BASE/'grids'/(key+'.npy'), grid['grid']))
    with np.load(checked(fields/(key+'.npz'),record['field_sha'])) as z:
        gain = z['gains']
        if (z['sites'].tolist()!=record['sites'] or str(z['sweep_sha'])!=SWEEP
                or str(z['grid_sha'])!=grid['grid'] or not np.isfinite(gain).all()):
            raise ValueError('field mismatch')
    so = checked(PRE/'base01/segments.so', SEGMENTS)
    result = []
    for row,site,power,code in select(record,index):
        sample = record['tasks'][row]['layouts'][code]
        db = gain[site]+power
        solver = evaluator(finder,y,tol,nodes,edges,xyz,db,np.zeros(len(db),bool),so,floor_xyz=xyz)
        src = [t for t in g['tasks'] if t['floor']==fid and str(t['source_row'])==row]
        [(number, ref)] = list(tasks(finder,y,tol,nodes,edges,src,solver))
        if str(number)!=row or ref['base']['points']!=prior['rows'][row]['base']['points']:
            raise ValueError('geometric reference changed')
        m = metrics(ref)
        strict = bool(m['confirmed'] and m['hit'] and m['material'])
        ref_state = 'change' if ref['kind'] in ('channel','separated','local') else ref['kind']
        errors = {k:abs(ref['base'][k]-sample['base'][k]) for k in ('cost','exposed','length','peak')}
        alt = sample.get('alt', sample['base'] if sample['state']=='same' else None)
        delta = None if alt is None or not ref['alt'] else abs(alt['cost']-ref['alt']['cost'])
        ok = (sample['state']==ref_state and strict==sample['strict'] and max(errors.values())<=TIE
              and (ref_state=='over' or (delta is not None and delta<=TIE)))
        result.append(dict(row=row,layout=code,position='ABC'[site],rank=record['sites'][site],
                           power=power,state=sample['state'],reference=ref_state,reason=ref['reason'],
                           mode=sample.get('mode'),strict=sample['strict'],reference_strict=strict,
                           exposed=sample['base']['exposed'],peak=sample['base']['peak'],
                           base_errors=errors,alt_cost=alt and alt['cost'],
                           reference_cost=ref['alt'] and ref['alt']['cost'],cost_error=delta,ok=ok))
        print(key,row,code,sample['state'],ref_state,strict,delta,ok,flush=True)
    print('done',key,round(time.monotonic()-start,2),flush=True)
    return dict(sha=digest(source),field=record['field_sha'],cases=result)


def run(solved,fields,output,workers):
    jobs = [(solved,fields,k,i) for i,k in enumerate(FLOORS)]
    floors = {}
    with ProcessPoolExecutor(workers) as pool:
        fs = {pool.submit(check,j):j[2] for j in jobs}
        for f in as_completed(fs):
            floors[fs[f]] = f.result()
    a = [r for k in FLOORS for r in floors[k]['cases']]
    summary = dict(n=len(a),floors=len(floors),agreement=sum(r['ok'] for r in a),
                   strict=sum(r['strict'] for r in a),states=Counter(r['state'] for r in a),
                   comparable=sum(r['cost_error'] is not None for r in a),
                   max_cost_error=max(r['cost_error'] or 0. for r in a),
                   max_base_error=max(max(r['base_errors'].values()) for r in a),tie=TIE)
    print(summary,flush=True)
    with output.open('x') as fp:
        json.dump(dict(summary=summary,floors=floors,script=digest(Path(__file__))),fp,
                  sort_keys=True,allow_nan=False,indent=2)
        fp.write('\n')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('solved','fields','output'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('--workers',type=int,default=4)
    args = parser.parse_args()
    run(args.solved,args.fields,args.output,args.workers)
