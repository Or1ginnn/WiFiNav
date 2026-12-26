"""Audit each physical route and export paired configuration counts, without raw scenes."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
from itertools import product
import json
from pathlib import Path

import numpy as np

PINS = dict(graph='803875f9fc5ddb750c454100f367db1f5722268ec939408d293d82dcf0af38af',
            fields='010dac53059691a991cdab8b458691c68f47b12fecd71eadb5d494dc263f141d',
            sweep='ca7e12ddd9c357b9bef030cfdca0d3db64e3b3a3192c2e711a5db9ee808ebdd4')
CODES = {''.join(f'{v:02d}' for v in s):s for s in product([0,9,15,21],repeat=3) if any(s)}
LABELS = ['n','strict','rescued','saved','changed','same','over','budget','loop','masked',
          'base_over','raw_strict']
METRICS = ['length','exposed','peak','mean_dbm','cost','hops','masked']


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def read(file, pin):
    if sha(file)!=pin:
        raise ValueError(f'digest mismatch {file}')
    return json.loads(file.read_text())


def write_csv(path, rows):
    with path.open('w',newline='') as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def validate(v):
    state = v['state']
    a = v['base']
    b = a if state=='same' else v.get('alt')
    fail = a['peak'] > 2+1.e-9
    if (state not in ('change','same','over','budget','loop') or (state=='over' and not fail)
            or (state=='change' and b is None) or (state in ('over','budget') and b)):
        raise ValueError('inconsistent solver state')
    for r in (a,b):
        if r and not (np.isfinite([r[k] for k in METRICS]).all() and
                      -1.e-9 <= r['exposed'] <= r['length']+1.e-7 and
                      r['cost']>=r['length']+r['exposed']-1.e-7 and
                      r['cost']<=r['length']+2*r['exposed']+1.e-7):
            raise ValueError('invalid integrated cost')
    if b and (b['peak']>min(a['peak'],2.)+1.e-9 or b['length']<a['length']-1.e-7
              or (not fail and b['cost']>a['cost']+1.e-7)):
        raise ValueError('invalid bound or recovery')
    raw = state=='change' and v['gap']>=.2 and (fail or a['exposed']-b['exposed']>=.5)
    masked = a['masked']>0. or bool(b and b['masked']>0.)
    hit = raw and not masked
    if masked!=v['masked'] or hit!=v['strict']:
        raise ValueError('strict mismatch')
    count = Counter(n=1,masked=int(masked),base_over=int(fail),raw_strict=int(raw),
                    strict=int(hit),rescued=int(hit and fail),saved=int(hit and not fail))
    count['changed' if state=='change' else state] = 1
    return count,b


def policy(by_task, layouts, choices):
    """In-sample upper bounds, all using the exact same 944 task denominator."""
    floors = defaultdict(list)
    for key, table in by_task.items():
        floors[key.split(':')[0]].append((key,table))
    def best(codes, lookup):
        return min(codes,key=lambda k:(-lookup[k]['strict'],-lookup[k]['rescued'],k))
    shared = best(choices,layouts)
    floor_total = Counter()
    task_total = Counter()
    per_floor = {}
    for name, subset in floors.items():
        estimates = {k:sum((v[k] for _,v in subset),Counter()) for k in choices}
        winner = best(choices,estimates)
        per_floor[name] = dict(code=winner,n=len(subset),strict=estimates[winner]['strict'])
        floor_total += estimates[winner]
        for _,v in subset:
            task_total += v[best(choices,v)]
    return dict(shared=shared,shared_n=layouts[shared]['strict'],floor=floor_total['strict'],
                task=task_total['strict'],floor_rescued=floor_total['rescued'],
                task_rescued=task_total['rescued'],per_floor=per_floor)


def run(args):
    graph = read(args.graph/'manifest.json', PINS['graph'])['files']
    fields = read(args.fields/'manifest.json', PINS['fields'])['floors']
    sweep = read(args.quality/'sweep.json',PINS['sweep'])
    quality = read(args.quality/'quality.json',sweep['quality_sha'])
    if set(graph)!=set(fields) or set(graph)!=set(sweep['sites']) or len(graph)!=70:
        raise ValueError('incomplete cohort')
    rows = []
    by_task = {}
    totals = {k:Counter() for k in CODES}
    inputs = {}
    all_choices = {str(n):[k for k,v in CODES.items() if sum(bool(i) for i in v)==n] for n in (1,2,3)}
    for key in sorted(graph):
        file = args.solved/(key+'.json')
        inputs[key] = sha(file)
        r = read(file,inputs[key])
        if (r['key']!=key or r['graph_sha']!=graph[key]['sha'] or r['field_sha']!=fields[key]['sha']
                or r['sites']!=sweep['sites'][key] or r['source']!=PINS['sweep']
                or sorted(r['tasks'])!=sorted(quality['decisions'][key]['kept'])):
            raise ValueError(key)
        for i,t in r['tasks'].items():
            if set(t['layouts'])!=set(CODES):
                raise ValueError('layout missing')
            task = key+':'+i
            by_task[task] = {}
            for k,v in t['layouts'].items():
                count,b = validate(v)
                by_task[task][k] = count
                totals[k].update(count)
                if v['state']=='change':
                    alt = t['paths'][v['path']]
                    if (v['path']<0 or any(alt[j]!=t['base_ids'][j] for j in [0,-1])
                            or len(set(alt))!=len(alt)):
                        raise ValueError('walk geometry')
                row = dict(task=task,code=k,A_site=r['sites'][0],B_site=r['sites'][1],C_site=r['sites'][2],
                           state=v['state'],strict=count['strict'],rescued=count['rescued'],
                           masked=count['masked'],raw_strict=count['raw_strict'],gap_m=v['gap'],
                           path_id=v['path'])
                for prefix,data in [('short',v['base']),('optimal',b)]:
                    row.update({prefix+'_'+x:data[x] if data else None for x in METRICS})
                rows.append(row)
    if len(by_task)!=944 or len(rows)!=944*63:
        raise ValueError('scope mismatch')
    layouts = []
    for k,(a,b,c) in CODES.items():
        group = sum(i>0 for i in (a,b,c))
        layouts.append(dict(code=k,A=a,B=b,C=c,active=group,**{v:totals[k][v] for v in LABELS}))
    groups = dict(all=list(CODES),**all_choices)
    for g,choices in all_choices.items():
        for power in (9,15,21):
            groups[g+'_'+str(power)] = [k for k in choices if set(CODES[k])<={0,power}]
    report = dict(pins=PINS,inputs=inputs,totals={},selection={},positions={})
    for g,choices in groups.items():
        summary = sum((totals[k] for k in choices),Counter())
        report['totals'][g] = {v:summary[v] for v in LABELS}
        report['selection'][g] = policy(by_task,totals,choices)
    for pos in range(3):
        options = [k for k in all_choices['1'] if CODES[k][pos]]
        report['positions']['ABC'[pos]] = {k:totals[k]['strict'] for k in options}
    args.out.mkdir(parents=True,exist_ok=True)
    write_csv(args.out/'layouts.csv',layouts)
    write_csv(args.out/'tasks.csv',rows)
    write_csv(args.out/'floor_choices.csv',[
        dict(floor=k,group=g,**r) for g,t in report['selection'].items() for k,r in t['per_floor'].items()])
    report['csv'] = {k:sha(args.out/k) for k in ('layouts.csv','tasks.csv','floor_choices.csv')}
    (args.out/'summary.json').write_text(json.dumps(report,sort_keys=True,allow_nan=False,indent=2)+'\n')
    for k,v in report['totals'].items():
        print(k,v['n'],v['strict'],v['rescued'],v['saved'],v['over'],v['masked'],v['budget'],v['loop'],
              {a:b for a,b in report['selection'][k].items() if a!='per_floor'})


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('quality','graph','fields','solved','out'):
        parser.add_argument(name,type=Path)
    run(parser.parse_args())
