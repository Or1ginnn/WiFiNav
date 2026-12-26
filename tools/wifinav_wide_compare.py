"""Audit all 36 shared single/dual layouts against the previous 944-task run.

Usage: python wifinav_wide_compare.py OLD/final W [--partial]
Read-only. stdout is one JSON document. Costs are compared at the solver's
tie tolerance. Distinct node sequences at the same cost are reported separately.
"""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path

# SHA-256 of the sorted input digest table in the previous summary.json.
OLD_TABLE = 'faa61da4dd22969c22375555f7a4ad3e3448eb5bbceffbe0b73fb6f29015e227'
TOL = 1.e-7
METRICS = ('length', 'cost', 'exposed', 'peak', 'mean_dbm', 'hops', 'masked')
STATES = ('same','change','over','budget','loop')


def paired_codes():
    """Enumerate the old mask independently of either production layout loop."""
    for levels in product((0,9,15,21), repeat=3):
        stations = [(i,dbm) for i,dbm in enumerate(levels) if dbm]
        if len(stations) not in (1,2):
            continue
        old = ''.join('%02d' % v for v in levels)
        slots = stations if len(stations)==2 else stations + [(-1,0)]
        new = ','.join(str(value) for pair in slots for value in pair)
        yield old, new


def load(root, key, pin=None):
    receipt = json.loads((root/'checks'/(key+'.json')).read_text())
    blob = (root/'solved'/(key+'.json')).read_bytes()
    digest = sha256(blob).hexdigest()
    if digest != receipt['solved_sha'] or (pin and pin != digest):
        raise ValueError(f'{root} {key} unverified solution')
    if not 0 <= receipt['max_error'] <= TOL:
        raise ValueError(f'{root} {key} invalid replay error')
    record = json.loads(blob)
    if record['key'] != key:
        raise ValueError(f'{root} {key} changed floor')
    tally = Counter(v['state'] for t in record['tasks'].values() for v in t['layouts'].values())
    if set(tally)-set(STATES) or any(receipt['counts'].get(k,0)!=tally[k] for k in STATES):
        raise ValueError(f'{root} {key} replay count mismatch')
    return record


def route(row, rec):
    if rec['state']=='same':
        return rec['base'], row['base_ids']
    if rec['state']=='change':
        j = rec['path']
        if not 0 <= j < len(row['paths']):
            raise ValueError('bad candidate path')
        return rec['alt'], row['paths'][j]
    return None, None


def compare(loc, old_task, new_task, old, new, totals, maxima, failures, ties):
    a = old_task['layouts'][old]
    b = new_task['layouts'][new]
    tags = []
    totals['pairs'] += 1
    totals['old_'+a['state']] += 1
    totals['new_'+b['state']] += 1
    for k in ('strict','masked'):
        totals['old_'+k] += int(a[k])
        totals['new_'+k] += int(b[k])
    for key in ('state','strict','masked'):
        if a[key]!=b[key]:
            tags.append(key)

    def diff(tag,x,y):
        delta = abs(float(x)-float(y))
        if not math.isfinite(delta):
            raise ValueError(f'nonfinite {tag} at {loc} {old}')
        maxima[tag] = max(maxima.get(tag,0.),delta)
        return delta > TOL

    for metric in METRICS:
        key = 'base_'+metric
        if diff(key,a['base'][metric],b['base'][metric]):
            tags.append(key)
    x,u = route(old_task,a)
    y,v = route(new_task,b)
    if x is not None and y is not None:
        totals['both_solved'] += 1
        changes = [k for k in METRICS if diff('optimal_'+k,x[k],y[k])]
        if diff('gap',a['gap'],b['gap']):
            changes.append('gap')
        if u == v:
            totals['same_path'] += 1
            tags.extend('optimal_'+k for k in changes)
        elif 'cost' in changes:
            tags.append('optimal_cost')
        else:
            totals['tied_paths'] += 1
            ties.append(dict(task=loc,old=old,code=new,changes=changes,
                             old_cost=x['cost'],new_cost=y['cost']))
    if tags:
        totals['mismatches'] += 1
        failures.append(dict(task=loc, old=old, code=new, fields=tags,
                             old_state=a['state'], new_state=b['state'],
                             old_cost=x and x['cost'], new_cost=y and y['cost']))


def run(old, wide, partial=False):
    pins = json.loads((old/'report'/'summary.json').read_text())['inputs']
    if (len(pins)!=70 or sha256(json.dumps(pins,sort_keys=True).encode()).hexdigest()!=OLD_TABLE):
        raise ValueError('unrecognized prior 944-task results')
    ready = {p.stem for p in (wide/'checks').glob('*.json')}
    if ready-set(pins) or (not partial and ready!=set(pins)):
        raise ValueError('incomplete or unexpected floor set, use --partial for progress')
    aliases = dict(paired_codes())
    if len(aliases)!=36 or len(set(aliases.values()))!=36:
        raise ValueError('invalid mapping')
    totals = Counter(floors=len(ready), tasks=0, pairs=0, mismatches=0, tied_paths=0)
    maxima, failures, ties, unresolved = {}, [], [], []
    for key in sorted(ready):
        prior = load(old, key, pins[key])
        active = load(wide, key)
        if (prior['sites']!=active['sites'][:3] or prior['graph_sha']!=active['graph_sha']
                or prior['source']!=active['source'] or prior['tasks'].keys()!=active['tasks'].keys()):
            raise ValueError(f'{key} different APs, mesh, or tasks')
        for tid,t in prior['tasks'].items():
            name = key+':'+tid
            nxt = active['tasks'][tid]
            if t['base_ids']!=nxt['base_ids']:
                raise ValueError(f'{name} geometry changed')
            totals['tasks'] += 1
            totals['all_layouts'] += len(nxt['layouts'])
            for code,rec in nxt['layouts'].items():
                if rec['state'] in ('budget','loop'):
                    unresolved.append(dict(task=name,code=code,state=rec['state'],
                                           mode=rec.get('mode'),labels=rec.get('labels')))
            for prev,code in aliases.items():
                if code not in nxt['layouts']:
                    raise ValueError(f'{name} missing shared configuration {code}')
                compare(name,t,nxt,prev,code,totals,maxima,failures,ties)
    complete = ready == set(pins)
    if complete and (totals['tasks']!=944 or totals['pairs']!=33984 or totals['old_strict']!=1972):
        raise ValueError('unexpected paired cohort')
    return dict(complete=complete, missing=sorted(set(pins)-ready),
                matched=bool(ready) and not failures, counts=dict(totals),
                max_abs_error=maxima, mismatches=failures, equal_cost_alternatives=ties,
                unresolved=unresolved)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('old', type=Path)
    parser.add_argument('wide', type=Path)
    parser.add_argument('--partial', action='store_true')
    result = run(**vars(parser.parse_args()))
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    if result['mismatches']:
        raise SystemExit(1)
