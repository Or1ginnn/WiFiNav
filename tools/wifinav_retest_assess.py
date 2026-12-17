"""Geometry-only ranking, then a fixed same-task comparison. No evaluation feedback."""
import math
from collections import Counter
from pathlib import Path
import sys

import numpy as np

from wifinav_grid2 import write, commit, digest, load, checked
from wifinav_retest_radio import OLD, inputs, read, SPECS
from wifinav_train_check import metrics
from wifinav_recovery import score, METRIC

PINS={'known':'a61b5c75fc2b756fad63d655e0fc422220da70c016239358816c8dcd05aebd63',
      'fresh':'dacbf3bf73e8ef62415688cd8d3f05a0a3566600e57d37c2afd016678ec19781'}


def choose(reports):
    a=reports[0]
    valid=[j for j,r in reports.items() if r['change']>a['change'] and r['groups']>=a['groups']
           and r['over']<=a['over'] and r['unknown']<=a['unknown']]
    def rank(i):
        r=reports[i]
        return -r['groups'],-r['change'],-r['gain'],r['extra'],i
    return min(valid,key=rank) if valid else 0


def gate(a,b,eligible,improved,potential,pending):
    need=(a['n']+19)//20
    target=(eligible+1)//2
    delta=b['change']-a['change']
    enough=eligible>=2 and potential>=need
    goal=delta>=need and improved>=target and b['over']<=a['over']
    clear=a['unknown']==b['unknown']==pending==0
    return dict(eligible=eligible,required_scenes=target,improved=improved,required_tasks=need,
                potential=potential,delta=delta,enough=enough,benefit=goal and enough,
                pending=pending,clear=clear,passed=enough and goal and clear,
                original=delta>=need and improved>=5 and b['over']<=a['over'] and not (a['unknown']+b['unknown']))


def uncertain(p,c):
    return (np.ptp(p,axis=1)>3)|(c[:,:2].min(axis=1)<=0)|((p.min(axis=1)<-75)&(p.max(axis=1)>=-75))


def data(root,scope,i,z,files,*,plan_pin=None):
    folder=root/scope/str(i)
    if not (folder/'done.json').exists():
        folder=root/(scope+'_retry')/str(i)
        meta=load(folder/'done.json')
        job=load(root/scope/'plan.json')['jobs'][i]
        assert meta['job']==i and meta['site']==job['site']
        assert meta['code']==digest(Path(__file__).with_name('wifinav_retest_radio.py'))
    else:
        meta=load(folder/'done.json')
    files[i]=digest(folder/'done.json')
    assert meta['plan']==(plan_pin or PINS[scope])
    with np.load(checked(folder/'signals.npz',meta['sha'])) as f:
        used,ix,p,c=f['used'],f['ix'],f['powers'],f['counts']
        assert np.array_equal(used,np.unique(z['ids'])) and meta['n']==len(used)
        assert np.array_equal(ix,np.flatnonzero(np.isnan(f['db']))) and meta['missing']==len(ix)
        values=f['db'].copy()
        values[ix]=p[:,2]
        unknown=np.isnan(values)
        assert not np.isinf(values).any() and np.array_equal(values,f['clean'],equal_nan=True)
        assert int(unknown.sum())==meta.get('unresolved',0)
        assert np.array_equal(unknown[ix],(c==-1).all(axis=1))
        assert np.isnan(p[unknown[ix]]).all() and np.isfinite(p[~unknown[ix]]).all()
        flags=np.zeros(len(values),bool)
        if len(ix):
            flags[ix]=uncertain(p,c)
        assert np.array_equal(flags,f['mask']) and int(flags.sum())==meta['uncertain']
        assert flags[unknown].all()
        # Use the optimistic bound for nominal scoring only. All decisions
        # use both extreme assignments, just as for initial missing cells.
        values[unknown]=-75.
        def field(v,u):
            db=np.full(len(z['rx']),np.nan)
            mask=np.ones(len(db),bool)
            db[used],mask[used]=v,u
            return db,mask
        return (field(values,flags),field(np.nan_to_num(f['db'],nan=-75.),np.isnan(f['db'])),
                [len(used),len(ix),int(flags.sum())])


def evaluate(root,scope,dest,*,plan_pin=None):
    pin=plan_pin or PINS[scope]
    dest.mkdir()
    plan=load(checked(root/scope/'plan.json',pin))
    assert plan['scope']==scope and list(map(tuple,plan['specs']))==list(SPECS)
    if scope=='fresh':
        checked(root/'geo/manifest.json',plan['geo'])
    groups={}
    for i,j in enumerate(plan['jobs']):
        groups.setdefault(j['key'],[]).append((i,j['j']))
    files={}
    fields={}
    choices={}
    results={}
    counts=np.zeros(3,dtype=int)
    for k,jobs in groups.items():
        info,z=inputs(OLD,k) if scope=='known' else read(root/'geo',k)
        before,after={},{}
        fields[k]={}
        for i,j in jobs:
            final,initial,stats=data(root,scope,i,z,files,plan_pin=pin)
            counts+=stats
            fields[k][j]=final
            before[j]=metrics(info['probes'],z,*initial,scorer=score)[0]
            after[j]=metrics(info['probes'],z,*final,scorer=score)[0]
        eligible=bool(len(after)>1 and any(e['islands'] for group in info['probes'] for e in group))
        choices[k]=dict(before=before,after=after,selected=choose(after),eligible=eligible)
    write(dest/'choices.json',choices)
    potential=improved=pending=0
    for k,choice in choices.items():
        info,z=inputs(OLD,k) if scope=='known' else read(root/'geo',k)
        lines=[t['lines'] for t in info['rows']]
        pair=[metrics(lines,z,*fields[k][j],scorer=score) for j in (0,choice['selected'])]
        a,b=[r[0] for r in pair]
        assert a['n']==b['n']==len(lines)
        if not choice['selected']:
            assert pair[0]==pair[1]
        if choice['eligible']:
            potential+=sum(item['base']['length']>2.05 and any(e['islands'] for e in g[1:])
                           for g,item in zip(lines,pair[0][1]))
        improved+=b['change']>a['change']
        transitions=Counter()
        for t,x,y in zip(info['rows'],pair[0][1],pair[1][1]):
            transitions[x['status']+'_'+y['status']]+=1
            for row in (x,y):
                row['row']=t['row']
                row['possible_extra']=bool(not row['channel'] and row['base']['high']>2.05 and any(
                    e['islands'] and alt['low']<=1.95 for e,alt in zip(t['lines'][1:],row['options'])))
                pending+=row['possible_extra']
        path=dest/(k+'.json')
        write(path,dict(pair=pair))
        results[k]=dict(j=choice['selected'],a=a,b=b,transitions=dict(transitions),sha=digest(path))
    totals=[{n:sum(r[name][n] for r in results.values()) for n in ('n','gain','change','over','unknown')}
            for name in ('a','b')]
    status=gate(*totals,sum(c['eligible'] for c in choices.values()),improved,potential,pending)
    write(dest/'summary.json',dict(commit=commit(),plan=pin,metric=METRIC,files=files,
          counts=counts.tolist(),choices=digest(dest/'choices.json'),results=results,totals=totals,
          gate=status if scope=='fresh' else None))
    print(counts,totals,status if scope=='fresh' else 'diagnostic only')


if __name__=='__main__':
    evaluate(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]))
