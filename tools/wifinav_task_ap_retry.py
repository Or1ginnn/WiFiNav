"""Bounded AP retries on the original 20 tasks, using the unchanged radio and solver."""
import argparse
from collections import defaultdict
from pathlib import Path
import shutil
import sys

import numpy as np
from scipy.optimize import linear_sum_assignment

import wifinav_task_ap as trial
from wifinav_grid2 import ROOT, checked, commit, digest, load, ranges, write
from wifinav_task_ap_assignment import location

BASE = ROOT/'runtime/diagnostics'
PILOT = BASE/'wifinav_task_ap_20261219_pilot01'
FULL = BASE/'wifinav_task_ap_20261219_full02'
PILOT_PICK = 'e878f25e6c29225090bd1d0b5dc7441167f3e32fcc10a8a8c6a1385c900b89d7'
PILOT_SOLVED = '56bef724055af728b1dcdd1b2edf2c4659a85ffc91ebbae104349881a480c786'
FULL_PICK = 'a7a5f5398a067834b5efd12158559787233c8d7a08a70c304699521ee589ec9a'
MIN_GAP = .20
GOAL = 10
EPS = 1.e-7


def metrics(row):
    a,b = row['base'], row['alt']
    if not b or b['verdict'] != 'pass':
        return dict(confirmed=False, gap_m=None, saved_m=None, improved=False, hit=False)
    gap = row.get('max_gap', 0.)
    saved = a['exposed']-b['exposed']
    certain = not a['uncertain'] and not b['uncertain']
    improvement = a['verdict']=='fail' or (certain and saved>EPS)
    return dict(confirmed=True, gap_m=gap, saved_m=saved, improved=improvement,
                hit=gap>=MIN_GAP and improvement,
                material=a['verdict']=='fail' or (certain and saved>=.5))


def assign(rows):
    """Maximize qualifying tasks, then fill with distinctly placed compliant fallbacks."""
    task_ids = sorted(rows,key=int)
    choices = {}
    for i in task_ids:
        x = [r for r in rows[i] if r['arm']!='original' and r['metrics']['confirmed']]
        ordered = sorted(x,key=lambda r:(not r['metrics']['hit'], -r['metrics']['gap_m'],
                                          -r['metrics']['saved_m'], r['site']['rank']))
        choices[i] = {location(r['site']['xyz']):r for r in reversed(ordered)}
    sites = sorted({point for v in choices.values() for point in v})
    cols = {p:j for j,p in enumerate(sites)}
    n = len(task_ids)
    # A hit outranks all fallbacks. A compliant fallback outranks leaving a task blank.
    fill_weight = 1 + n*(1+len(sites))
    hit_weight = (n+1)*fill_weight
    cost = np.full((n,len(sites)+n),np.inf)
    for j,i in enumerate(task_ids):
        for k,p in enumerate(reversed(choices[i])):
            r = choices[i][p]
            cost[j,cols[p]] = k - fill_weight - r['metrics']['hit']*hit_weight
        cost[j,len(sites)+j] = 0
    left,right = linear_sum_assignment(cost)
    return {task_ids[j]:choices[task_ids[j]][sites[k]] if k<len(sites) else None
            for j,k in zip(left,right)}


def source(root, sha):
    out = root/'screen'
    m = load(checked(out/'manifest.json',sha))
    p = load(checked(out/'plan.json',m['plan']))
    assert (p['stage'],p['step'],p['spec']) == ('screen',.05,trial.radio.SPEC)
    assert p['nominations'] == digest(root/'nominate/nominations.json')
    if 'source' in p:
        assert p['commit']==m['commit']==commit()
        assert p['source']==digest(root.parent/'retry.json')
    return out,p,m


def read_rows(src, queue, index):
    out,p,m = src
    for job in p['jobs']:
        key,floor = job['key'],job['floor']
        rec = load(checked(out/'solved'/(key+'.json'),m['files'][key]))
        assert rec['job']==job and rec['plan']==m['plan']
        checked(Path(rec['source']),rec['signal'])
        index[(floor,location(job['site']['xyz']))] = (out,job,rec)
        for i,row in rec['rows'].items():
            sites = queue[floor][i]
            candidates = [s for s in sites if s['xyz']==job['site']['xyz']]
            assert len(candidates)==1
            s = candidates[0]
            yield floor,i,dict(row,site=s,arm=trial.arm_of(s),metrics=metrics(row),
                               signal_path=rec['source'],signal=rec['signal'])


def start(root, extra):
    a = load(checked(PILOT/'nominate/nominations.json',PILOT_PICK))
    b = load(checked(FULL/'nominate/nominations.json',FULL_PICK))
    manual = load(extra/'nominations.json') if extra else None
    if manual:
        assert manual['protocol']==digest(PILOT/'protocol.json')
        assert set(manual['floors'])==set(a['floors'])
        assert all(set(manual['floors'][k]['rows'])==set(f['rows']) for k,f in a['floors'].items())
    q = {}
    for k,f in a['floors'].items():
        q[k] = {}
        for i,r in f['rows'].items():
            assert b['floors'][k]['graph']==f['graph']
            new = b['floors'][k]['rows'][i]['sites'][1:-1]
            if manual:
                assert manual['floors'][k]['graph']==f['graph']
                new += manual['floors'][k]['rows'][i]['sites'][1:-1]
            sites = {}
            for s in r['sites']+new:
                assert not s['failed']
                sites.setdefault(location(s['xyz']),s)
            q[k][i] = list(sites.values())
    assert sum(map(len,q.values()))==20
    root.mkdir(exist_ok=True)
    p = root/'retry.json'
    if p.exists():
        raise FileExistsError(p)
    write(p,dict(commit=commit(), driver=digest(Path(__file__)),
                 old_plan=PILOT_SOLVED, pilot=PILOT_PICK, full=FULL_PICK,
                 extra=digest(extra/'nominations.json') if extra else None,
                 model_revision=None, min_gap_m=MIN_GAP, target=GOAL, queue=q))
    print('protocol',digest(p),'candidate counts',sorted(len(s)-1 for f in q.values() for s in f.values()),flush=True)


def replay_completed(root, q):
    by_floor = {k:{i:[] for i in f} for k,f in q.items()}
    index = {}
    orig = source(PILOT,PILOT_SOLVED)
    for src in [orig, *(source(p,digest(p/'screen/manifest.json'))
                           for p in sorted(root.glob('round[0-9][0-9]')) if (p/'screen/manifest.json').is_file())]:
        for floor,i,row in read_rows(src,q,index):
            choices = by_floor[floor][i]
            assert all(location(r['site']['xyz'])!=location(row['site']['xyz']) for r in choices)
            choices.append(row)
    for f in by_floor.values():
        for rows in f.values():
            rows.sort(key=lambda r:r['arm']!='original')
            assert rows[0]['arm']=='original' and len(rows)>=3
            assert sum(r['arm']=='original' for r in rows)==1
            a = rows[0]
            assert all(a['spl']==r['spl'] and a['base']['points']==r['base']['points'] for r in rows)
    selected = {k:assign(f) for k,f in by_floor.items()}
    return orig, by_floor, selected, index


def status(by_floor, selected):
    rows = []
    for k,f in by_floor.items():
        for i,opts in f.items():
            r = selected[k][i]
            rows.append(dict(id=f'{k}:{i}', tested_new=len(opts)-1,
                             original=opts[0]['metrics'],
                             selected=(dict(site=r['site']['rank'],**r['metrics']) if r else None)))
    def count(name,which):
        return sum(bool(r[which]) and r[which].get(name,False) for r in rows)
    return dict(n=len(rows), initial_hits=count('hit','original'), selected_hits=count('hit','selected'),
                selected_geometry=sum((r['selected'] or {}).get('gap_m',0.)>=MIN_GAP for r in rows),
                tested=sum(r['tested_new'] for r in rows), min_gap_m=MIN_GAP, target=GOAL, tasks=rows)


def plan_round(root, number):
    pfile = root/'retry.json'
    p = load(pfile)
    assert p['driver']==digest(Path(__file__)) and p['commit']==commit()
    q = p['queue']
    orig,rows,selected,index = replay_completed(root,q)
    summary = status(rows,selected)
    print('screen', {k:v for k,v in summary.items() if k!='tasks'},flush=True)
    if number>1 and not (root/f'round{number-1:02d}/screen/manifest.json').is_file():
        raise ValueError('the previous round is incomplete')
    target = root/f'round{number:02d}'
    if target.exists():
        raise FileExistsError(target)
    jobs = {}
    if summary['selected_hits']<GOAL:
        for k,f in q.items():
            for i,sites in f.items():
                pick = selected[k][i]
                if pick and pick['metrics']['hit']:
                    continue
                seen = {location(r['site']['xyz']) for r in rows[k][i]}
                for s in sites[3:]:
                    point = location(s['xyz'])
                    if point in seen:
                        continue
                    key = f'{k}.{s["rank"]}'
                    known_field = index.get((k,point))
                    orig_job, = (j for j in orig[1]['jobs'] if j['floor']==k and j['prior']['rank']==j['site']['rank'])
                    job = jobs.setdefault(key,dict(orig_job,key=key,site=s,rows=[]))
                    assert job['site']['xyz']==s['xyz']
                    job['rows'].append(i)
                    if known_field:
                        assert known_field[1]['rx']==job['rx'] and known_field[1]['mesh']==job['mesh']
                    break
    write(root/'status.json',dict(summary,reason='target' if summary['selected_hits']>=GOAL else 'search' if jobs else 'exhausted'))
    if not jobs:
        return False
    out = target/'screen'
    (target/'nominate').mkdir(parents=True)
    out.mkdir()
    for k in {j['floor'] for j in jobs.values()}:
        sha, = {j['rx'] for j in jobs.values() if j['floor']==k}
        shutil.copyfile(checked(orig[0]/(k+'.npy'),sha),out/(k+'.npy'))
    n = target/'nominate/nominations.json'
    write(n,dict(source=digest(pfile),round=number))
    plan = dict(orig[1],commit=commit(),driver=digest(trial.CODE),source=digest(pfile),
                nominations=digest(n),jobs=sorted(jobs.values(),key=lambda j:(j['n'],j['key'])))
    dest = out/'plan.json'
    write(dest,plan)
    pin = digest(dest)
    reused = 0
    for j in plan['jobs']:
        cached = index.get((j['floor'],location(j['site']['xyz'])))
        if not cached:
            continue
        old_dir,old_job,rec = cached
        for a,b in ranges(j['n']):
            prev = old_dir/old_job['key']/str(a)
            proof = load(checked(prev/'done.json',rec['blocks'][str(a)]))
            assert (proof['key'],proof['start'],proof['end'])==(old_job['key'],a,b)
            block = out/j['key']/str(a)
            block.mkdir(parents=True)
            shutil.copyfile(checked(prev/'rx.npz',proof['sha']),block/'rx.npz')
            write(block/'done.json',dict(proof,plan=pin,key=j['key'],reused=rec['blocks'][str(a)]))
        reused+=1
    print('round',number,pin,len(jobs),'fields; reused',reused,flush=True)
    return True


def export(root, out):
    p = load(root/'retry.json')
    _,rows,selected,_ = replay_completed(root,p['queue'])
    summary = status(rows,selected)
    floors,arms,items = {},defaultdict(list),[]
    for k,f in rows.items():
        maps,slots = [],{}
        for i,opts in f.items():
            opts = sorted(opts,key=lambda r:(r['arm']!='original', r['site']['rank']))
            pick = selected[k][i]
            sel = next((j for j,r in enumerate(opts) if r is pick),None)
            arms['original'].append(opts[0])
            arms['random'].extend(r for r in opts if r['arm']=='random')
            if pick:
                arms['selected'].append(pick)
            options = []
            for r in opts:
                sig = r['signal']
                if sig not in slots:
                    slots[sig] = len(maps)
                    maps.append(trial.map_layer(r['signal_path'],sig,.05))
                options.append(dict({a:b for a,b in r.items() if a not in ('signal_path','native')},map=slots[sig]))
            items.append(dict(id=f'{k}:{i}',floor=k,row=i,category=opts[0]['cat'],selected=sel,
                              selection_reason='retry_hit' if pick and pick['metrics']['hit'] else 'retry_fallback' if pick else 'unresolved',
                              geometry_status=None,options=options))
        floors[k]=dict(maps=maps)
    summary.update(batch_state=load(root/'status.json')['reason'],
                   rounds={d.name:digest(d/'screen/manifest.json') for d in sorted(root.glob('round[0-9][0-9]'))
                           if (d/'screen/manifest.json').is_file()}, floors=len(floors),counts={k:dict(trial.counts(v),gap20=sum(r['metrics']['hit'] for r in v)) for k,v in arms.items()},
                   step=.05,stage='screen',commit=commit(),manifest=digest(root/'retry.json'))
    out.mkdir()
    write(out/'view.json',dict(summary=summary,floors=floors,tasks=items))
    write(out/'summary.json',summary)
    write(out/'manifest.json',dict(view=digest(out/'view.json'),summary=digest(out/'summary.json')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['start','plan','export'])
    parser.add_argument('root',type=Path)
    parser.add_argument('--extra',type=Path)
    parser.add_argument('--round',type=int,default=1)
    parser.add_argument('--output',type=Path)
    a=parser.parse_args()
    if a.action=='start':
        start(a.root.resolve(),a.extra)
    elif a.action=='plan':
        sys.exit(0 if plan_round(a.root.resolve(),a.round) else 4)
    else:
        export(a.root.resolve(), a.output)


if __name__ == '__main__':
    main()
