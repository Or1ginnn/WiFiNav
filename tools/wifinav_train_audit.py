"""Read-only follow-up to the frozen A/B screen. Never pass task results to site selection."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np

from wifinav_grid2 import checked, commit, digest, load, write, ROOT
from wifinav_train_check import inputs, choose_site
from wifinav_train_pairs import SITES, COHORT, schedule


def summary(rows):
    counts=Counter()
    for r in rows:
        counts['n']+=1
        counts['short']+=r['short']
        counts['alternate']+=r['alternate']
        counts['channel']+=r['channel']
        counts['eligible']+=r['channel'] and not r['short']
        counts['eligible_active']+=r['channel'] and not r['short'] and r['active']
        for tag in ('a','b'):
            counts[tag]+=r[tag]
            counts[tag+'_unknown']+=r[tag+'_status']=='unknown'
        counts['added']+=r['b'] and not r['a']
        counts['lost']+=r['a'] and not r['b']
    return dict(counts)


def audit(root,out):
    out.mkdir()
    dev=load(checked(root/'develop01/summary.json',COHORT))['results']
    independent=load(root/'assess01/summary.json')
    sites=load(checked(root/'sites.json',SITES))['sites']
    assert independent['plan']==digest(root/'pair01/plan.json')
    active=schedule(root)
    reports={}
    files={}
    details=[]
    for scope in ('develop01','assess01'):
        cohort=[]
        floors={}
        for key,d in dev.items():
            if d['dev']!=(scope=='develop01'):
                continue
            r=d if d['dev'] else independent['results'][key]
            enabled=bool(d['geometric'] and not d['before']['change']) if d['dev'] else key in active
            src=root/scope/(key+'.json')
            files[key]=digest(src)
            if not d['dev']:
                assert r['sha']==files[key]
            result=load(src)
            candidates=result['probes']
            assert sites[key]['original_valid'] and r['picked']==result['picked']==choose_site(candidates)
            assert not r['picked'] or enabled
            assert len(candidates)==(len(sites[key]['points']) if d['dev'] or enabled else 1)
            info,_=inputs(root,key)
            g=load(checked(ROOT/info['geometry'],info['sha']))
            categories={t['source_row']:t['category'] for t in g['tasks'] if t['floor']==key.split('.')[1]}
            before,after=result['task_results']
            assert len(categories)==len(info['rows'])==len(before[1])==len(after[1])
            assert before[0]==r['a'] and after[0]==r['b']
            if not r['picked']:
                assert before==after
            rows=[]
            for task,a,b in zip(info['rows'],before[1],after[1]):
                row=task['row']
                assert row==a['row']==b['row']
                opts=task['lines'][1:]
                assert all(e['gap']>=1 for e in opts)
                channel=any(e['islands'] for e in opts)
                assert not (a['channel'] or b['channel']) or channel
                assert a['base']['length']==b['base']['length']
                rows.append(dict(key=key,row=row,category=categories.pop(row),active=enabled,
                         short=a['base']['length']<=2.05,alternate=bool(opts),channel=channel,
                         a=a['channel'],b=b['channel'],a_status=a['status'],b_status=b['status']))
            assert not categories
            cohort.extend(rows)
            floors[key]=dict(summary(rows),active=enabled,picked=r['picked'],
                             probe_a=candidates[0]['change'],probe_b=candidates[r['picked']]['change'],
                             probe_best=max(c['change'] for c in candidates),
                             improved_candidates=sum(c['change']>candidates[0]['change'] for c in candidates),
                             no_unknown=sum(not c['unknown'] for c in candidates))
        totals=summary(cohort)
        assert len(floors)==10 and totals['n']==(184 if scope=='develop01' else 512)
        macro=[float(np.mean([v[k]/v['n'] for v in floors.values()])) for k in ('a','b')]
        counts={c:summary([r for r in cohort if r['category']==c]) for c in sorted(set(r['category'] for r in cohort))}
        reports[scope]=dict(total=totals,macro=macro,categories=counts,floors=floors)
        print(scope,totals,macro)
        details.extend(cohort)
    plan=load(root/'pair01/plan.json')
    missing=total=0
    for i,task in enumerate(plan['jobs']):
        d=root/'pair01'/str(i)
        meta=load(checked(d/'done.json',independent['files'][str(i)]))
        assert meta['plan']==independent['plan']
        with np.load(checked(d/'signals.npz',meta['sha'])) as z:
            assert len(z['db'])==meta['n'] and np.isnan(z['db']).sum()==meta['missing']
            assert np.array_equal(np.isfinite(z['db']),z['paths']>0)
            missing+=meta['missing']
            total+=meta['n']
    write(out/'rows.json',details)
    write(out/'summary.json',dict(commit=commit(),rows=digest(out/'rows.json'),reports=reports,files=files,
          samples=total,missing=missing,assess=digest(root/'assess01/summary.json'),dev=COHORT))
    print(total,missing)


if __name__=='__main__':
    audit(Path(sys.argv[1]),Path(sys.argv[2]))
