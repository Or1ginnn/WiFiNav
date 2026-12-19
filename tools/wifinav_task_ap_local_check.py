"""Compare one more AP per unresolved task under the old and local proposal rules."""
import argparse
from collections import defaultdict
from pathlib import Path
import shutil

import wifinav_task_ap as trial
from wifinav_grid2 import checked, commit, digest, load, ranges, write
from wifinav_task_ap_assignment import location
from wifinav_task_ap_retry import PILOT, PILOT_SOLVED, assign, metrics, status

RETRY = PILOT.with_name('wifinav_task_ap_20261219_retry01')
QUEUE = '39f70909da2092c27fca5b4a2b9104f77ae6d3306d51ccbc1160b6c8cef6ad1b'
OLD_PLAN = '10b9be7c7e97cfea475b5197b93fa7d9f0312f97e3cad1e3091865c6c67965c4'
LOCAL = '67b7c5906404184b161bf52b341204c03ce20d020dd90eb4df8c9f32b274908e'


def source(out, pin, solved=False):
    p = load(checked(out/'plan.json',pin))
    assert p['driver']==digest(trial.CODE) and p['code']==digest(Path(trial.radio.__file__))
    assert (p['stage'],p['step'],p['spec'])==('screen',.05,trial.radio.SPEC)
    if not solved:
        return p
    m = load(out/'manifest.json')
    assert m['plan']==pin and m['commit']==p['commit'] and set(m['files'])=={j['key'] for j in p['jobs']}
    rows = defaultdict(dict)
    for j in p['jobs']:
        key = j['key']
        r = load(checked(out/'solved'/(key+'.json'),m['files'][key]))
        assert r['job']==j and r['plan']==pin and set(r['rows'])==set(j['rows'])
        for i,row in r['rows'].items():
            xyz = location(j['site']['xyz'])
            assert xyz not in rows[j['floor'],i]
            rows[j['floor'],i][xyz] = dict(row,site=j['site'],arm=trial.arm_of(j['site']),
                metrics=metrics(row),signal=r['signal'],source=r['source'])
    return rows


def pilot():
    p = load(checked(PILOT/'screen/manifest.json',PILOT_SOLVED))
    return source(PILOT/'screen',p['plan'],True)


def same_field(a,b):
    return all(a[k]==b[k] for k in ('key','floor','mesh','geometry','rx','n')) and a['site']['xyz']==b['site']['xyz']


def prepare(out, nominated):
    n = load(checked(nominated,LOCAL))
    assert n['commit']==commit() and n['protocol']==digest(PILOT/'protocol.json')
    q = load(checked(RETRY/'retry.json',QUEUE))['queue']
    old = source(RETRY/'round01/screen',OLD_PLAN)
    initial = pilot()
    by_task = {(j['floor'],i):j for j in old['jobs'] for i in j['rows']}
    assert set(initial)=={(k,i) for k in q for i in q[k]} and len(initial)==20 and len(by_task)==19
    assert {k:set(f['rows']) for k,f in n['floors'].items()}=={k:set(f) for k,f in q.items()}
    selected, choices = {},[]
    for (k,i),j in sorted(by_task.items()):
        available = n['floors'][k]['rows'][i]['sites'][1:-1]
        s = next(s for s in available if location(s['xyz']) not in initial[k,i])
        assert not s['failed'] and trial.arm_of(s)=='geometry'
        key = f"{k}.{s['rank']}"
        entry = selected.setdefault(key,dict(j,key=key,site=s,rows=[]))
        assert entry['site']['xyz']==s['xyz']
        entry['rows'].append(i)
        choices.append(dict(floor=k,row=i,old=j['site'],local=s,
            same=location(s['xyz'])==location(j['site']['xyz'])))
    # The plan lists all task/AP pairs even when a field can be reused.
    (out/'nominate').mkdir(parents=True)
    write(out/'nominate/nominations.json',dict(commit=commit(),local=LOCAL,initial=PILOT_SOLVED,
        old_queue=QUEUE,old_next=OLD_PLAN,choices=choices,model_revision=None,
        scope='same 19 unresolved tasks, one additional ranked AP per proposal rule'))
    screen = out/'screen'
    screen.mkdir()
    for k in {j['floor'] for j in selected.values()}:
        pin, = {j['rx'] for j in selected.values() if j['floor']==k}
        shutil.copyfile(checked(PILOT/'screen'/(k+'.npy'),pin),screen/(k+'.npy'))
    plan = dict(old,commit=commit(),source=digest(out/'nominate/nominations.json'),
        nominations=digest(out/'nominate/nominations.json'),jobs=sorted(selected.values(),key=lambda j:(j['n'],j['key'])))
    write(screen/'plan.json',plan)
    print('plan',digest(screen/'plan.json'),'same next AP',sum(c['same'] for c in choices),
          'fields',len(selected),'blocks',sum(len(list(ranges(j['n']))) for j in selected.values()),flush=True)


def reuse(out):
    dest = out/'screen'
    pin = digest(dest/'plan.json')
    plan = source(dest,pin)
    assert plan['commit']==commit()
    old_pin = load(checked(PILOT/'screen/manifest.json',PILOT_SOLVED))['plan']
    sources = [(d,p,source(d,p)) for d,p in ((PILOT/'screen',old_pin),(RETRY/'round01/screen',OLD_PLAN))]
    evidence = []
    for j in plan['jobs']:
        key = j['key']
        for d,p,s in sources:
            if not any(same_field(j,job) for job in s['jobs']):
                continue
            for a,b in ranges(j['n']):
                block = dest/key/str(a)
                receipt = d/key/str(a)/'done.json'
                if block.exists() or not receipt.is_file():
                    continue
                # The old renderer publishes this receipt only after writing the array.
                prev = load(receipt)
                assert (prev['plan'],prev['key'],prev['start'],prev['end'])==(p,key,a,b)
                source_array = checked(receipt.with_name('rx.npz'),prev['sha'])
                block.mkdir(parents=True)
                shutil.copyfile(source_array,block/'rx.npz')
                write(block/'done.json',dict(prev,plan=pin,reused=digest(receipt)))
                evidence.append(str(receipt))
    write(out/'reuse.json',dict(plan=pin,receipts=evidence))
    print('reused blocks',len(evidence),flush=True)


def compare(out, dest):
    old = source(RETRY/'round01/screen',OLD_PLAN,True)
    new_screen = out/'screen'
    new = source(new_screen,digest(new_screen/'plan.json'),True)
    picks = load(checked(out/'nominate/nominations.json',load(new_screen/'plan.json')['nominations']))['choices']
    keys = {(c['floor'],c['row']) for c in picks}
    assert keys==set(old)==set(new)
    start = pilot()
    combined = defaultdict(dict)
    both = []
    for k,i in start:
        opts = list(start[k,i].values())
        if (k,i) in keys:
            a, = old[k,i].values()
            b, = new[k,i].values()
            assert a['base']['points']==b['base']['points']==opts[0]['base']['points']
            if location(a['site']['xyz'])==location(b['site']['xyz']):
                assert a['metrics']==b['metrics']
                opts.append(a)
            else:
                opts.extend((a,b))
            both.append(dict(id=f'{k}:{i}',old_ap=a['site']['rank'],local_ap=b['site']['rank'],
                old=a['metrics'],local=b['metrics']))
        combined[k][i] = sorted(opts,key=lambda r:r['arm']!='original')
    selected = {k:assign(v) for k,v in combined.items()}
    summary = status(combined,selected)
    summary.update(paired=both,paired_old_hits=sum(r['old']['hit'] for r in both),
        paired_local_hits=sum(r['local']['hit'] for r in both),same_next=sum(c['same'] for c in picks),
        stage='screen',step=.05,commit=commit(),manifest=digest(new_screen/'manifest.json'),
        comparison_manifest=digest(RETRY/'round01/screen/manifest.json'),
        floors=len(combined),counts={})
    items, floors, arms = [],{},defaultdict(list)
    for k,tasks in combined.items():
        maps,slots = [],{}
        for i,opts in tasks.items():
            pick = selected[k][i]
            arms['original'].append(opts[0]); arms['random'].extend(x for x in opts if x['arm']=='random')
            if pick:
                arms['selected'].append(pick)
            choices = []
            for r in opts:
                sig=r['signal']
                if sig not in slots:
                    slots[sig]=len(maps)
                    maps.append(trial.map_layer(r['source'],sig,.05))
                choices.append(dict({a:b for a,b in r.items() if a not in ('source','native')},map=slots[sig]))
            items.append(dict(id=f'{k}:{i}',floor=k,row=i,category=opts[0]['cat'],
                selected=next((j for j,x in enumerate(opts) if x is pick),None),options=choices,
                selection_reason='retry_hit' if pick and pick['metrics']['hit'] else 'retry_fallback' if pick else 'unresolved'))
        floors[k]=dict(maps=maps)
    summary['counts']={k:dict(trial.counts(v),gap20=sum(r['metrics']['hit'] for r in v)) for k,v in arms.items()}
    dest.mkdir()
    write(dest/'summary.json',summary)
    write(dest/'view.json',dict(summary=summary,floors=floors,tasks=items))
    write(dest/'manifest.json',dict(view=digest(dest/'view.json'),summary=digest(dest/'summary.json')))
    print({k:v for k,v in summary.items() if k not in ('tasks','paired')},flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','reuse','compare'])
    parser.add_argument('root',type=Path)
    parser.add_argument('other',type=Path,nargs='?')
    a = parser.parse_args()
    if a.action=='reuse':
        reuse(a.root)
    else:
        if a.other is None:
            parser.error('prepare requires nominations.json; compare requires a fresh output directory')
        {'prepare':prepare, 'compare':compare}[a.action](a.root.resolve(),a.other.resolve())
