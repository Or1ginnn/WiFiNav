"""Train site audit. Task-level reporting follows the map-only site decision."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np
from scipy.spatial import cKDTree

from wifinav_grid2 import checked, load, digest, commit, write
from wifinav_site import OLD, PREV, part, probe_ids, shortlist
from wifinav_retest_radio import read
from wifinav_retest_assess import choose, data, evaluate
from wifinav_retest_verify import classify, train
from wifinav_train_check import metrics
from wifinav_recovery import score

PLAN='7eb0696a1932e4eff813afbf993528cf575cc2a61959cdaa4ad932b720ef8caf'


def lengths(groups,z):
    return [float(part(z,g[0])[1].sum()) for g in groups]


def access(groups,z):
    """A task has a tested alternative and both sides follow a tested corridor.

    Require a continuous metre on each leg within half a metre of a probe.
    This is a measure of overlap, not a doorway or exact-path certificate.
    """
    pairs=[]
    for group in groups:
        for e in group[1:]:
            if e['islands']:
                pairs.append((set(e['islands']),group[0],e))
    return pairs


def overlap(a,b,z):
    def fit(e,target):
        p,d,_=part(z,e)
        near=target.query(p)[0]<=.5
        run=0.
        for length,yes in zip(d,near[:-1]&near[1:]):
            run=(run+length if yes else 0.)
            if run>=1.:
                return True
        return False
    refs={}
    def index(e):
        if e['line'] not in refs:
            refs[e['line']]=cKDTree(part(z,e)[0])
        return refs[e['line']]
    possible=set()
    covered=set()
    switched=set()
    for tags,short,other in access(a,z):
        possible.add(short['line'])
        for sites,s,t in access(b,z):
            if tags.isdisjoint(sites):
                continue
            if fit(short,index(s)) and fit(other,index(t)):
                covered.add(short['line'])
                break
            if fit(short,index(t)) and fit(other,index(s)):
                switched.add(short['line'])
    return dict(alternatives=len(possible),aligned=len(covered),opposite_only=len(switched-covered))


def sensitivity(probes,z,db,mask):
    """Collect all unknown cells of pairs whose pass or detour state is undecided."""
    totals,rows=metrics(probes,z,db,mask,scorer=score)
    critical=set()
    any_gain=[]
    observed=[]
    undecided=0
    for grp,row in zip(probes,rows):
        if row['channel']:
            observed.append(grp)
        maybe=row['base']['high']>2.05 and any(e['islands'] and o['low']<=1.95
                                                for e,o in zip(grp[1:],row['options']))
        if maybe and not row['channel']:
            any_gain.append(grp)
        if row['status']=='unknown' or (maybe and not row['channel']):
            undecided+=1
            for e in grp:
                ids=part(z,e)[2]
                critical.update(ids[mask[ids]].tolist())
    bounds=dict(undecided=undecided,possible=len(any_gain),cells=len(critical),
                short=sum(x<=10 for x in lengths(observed,z)))
    return totals,bounds,sorted(critical),observed


def verify_plan(root):
    plan=load(checked(root/'fresh/plan.json',PLAN))
    audit=load(checked(root/'fresh/screen.json',plan['screen']))
    geom=load(checked(root/'geo/manifest.json',plan['geo']))
    split=load(checked(root/'geo/split.json',geom['split']))
    assert len(geom['files'])==len(audit)==10
    assert not set(split['excluded']) & {s for _,s,_,_ in split['selected']}
    assert set(audit)==set(geom['files'])=={s+'.'+f for _,s,f,_ in split['selected']}
    frozen=[]
    for k,record in audit.items():
        assert record['shortlist']==shortlist(k,{int(i):r for i,r in record['proxies'].items()})
        for j in record['shortlist']:
            frozen.append(dict(key=k,j=j,site=record['sites'][j]))
    assert frozen==plan['jobs']
    for i,job in enumerate(frozen):
        meta=load(root/'fresh'/str(i)/'done.json')
        assert meta['code']==plan['code'] and meta['job']==i and meta['site']==job['site']
        assert meta['commit']==plan['commit'] and meta['plan']==PLAN
    return plan


def audit(root,folder,out):
    new=root!=OLD
    if new:
        plan=verify_plan(root)
        evaluate(root,'fresh',folder,plan_pin=PLAN)
        cross=train(root,'fresh',folder,plan_pin=PLAN)
        results=load(folder/'summary.json')
    else:
        results=load(checked(folder/'summary.json',PREV))
        plan=load(checked(root/'fresh/plan.json',results['plan']))
        cross=None
    chosen=load(checked(folder/'choices.json',results['choices']))
    evidence={}
    jobs=plan['jobs']
    lens=[[],[]]
    counter=Counter()
    for k,r in results['results'].items():
        info,z=read(root/'geo',k)
        assert k==info['key']
        probes=info['probes']
        tasks=[t['lines'] for t in info['rows']]
        assert len(tasks)==r['a']['n']
        stats=overlap(tasks,probes,z)
        counter.update(stats)
        for l,groups in zip(lens,[probes,tasks]):
            l.extend(lengths(groups,z))
        row=chosen[k]
        assert choose({int(j):x for j,x in row['after'].items()})==r['j']
        base=r['a']
        counter['new_sites']+=len(row['after'])-1
        counter['moved']+=int(bool(r['j']))
        tests={}
        for i,job in enumerate(jobs):
            if job['key']!=k:
                continue
            files={}
            (v,u),_,_=data(root,'fresh',i,z,files,plan_pin=results['plan'])
            assert files[i]==results['files'][str(i)]
            report,bounds,indices,observed=sensitivity(probes,z,v,u)
            j=job['j']
            assert report==row['after'][str(j)]
            # For diagnosis only. These task overlaps never enter choose().
            if observed:
                bounds['represented']=overlap(tasks,observed,z)['aligned']
            tests[j]=dict(job=i,details=bounds,critical=indices)
            verdict=classify(z,probes,np.where(u,np.nan,v))
            assert all(verdict[n]==report[n] for n in ('n','change','unknown','over','gain'))
            a=row['after']['0']
            if report['change']>a['change']:
                counter['more']+=1
                if report['unknown']>a['unknown']:
                    counter['unknown_veto']+=1
                if report['over']>a['over']:
                    counter['over_veto']+=1
                if report['groups']<a['groups']:
                    counter['groups_veto']+=1
        evidence[k]=dict(support=stats,tests=tests)
    summary=dict(commit=commit(),plan=results['plan'],score=digest(folder/'summary.json'),
                 counter=counter,quantiles=[np.percentile(l,[25,50,75]).tolist() for l in lens],
                 counts=[len(l) for l in lens],cross=cross)
    out.mkdir()
    write(out/'evidence.json',evidence)
    summary['evidence']=digest(out/'evidence.json')
    write(out/'summary.json',summary)
    print(summary)


if __name__=='__main__':
    root=Path(sys.argv[1])
    if sys.argv[2]=='seen':
        audit(OLD,OLD/'fresh_scores02',root/'seen')
    else:
        assert sys.argv[2]=='new'
        audit(root,root/'scores',root/'audit')
