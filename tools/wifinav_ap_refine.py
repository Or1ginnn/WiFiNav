"""Screen and audit capped full-field trials, matching distinct APs within each floor."""
import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

import wifinav_task_ap as trial
from wifinav_ap_extend import LOCKED, RECHECK, PILOT_VERSION, DRIVER, prepare, check, strong
from wifinav_ap_pool import PARENT, STEM, view20, Signals, CODE as POOL_CODE
from wifinav_ap_dense import POOL, CODE as DENSE_CODE
from wifinav_grid2 import checked, digest, load, write, commit, require
from wifinav_task_ap_assignment import assign_unique, location
from wifinav_task_ap_retry import metrics

ARCHIVES={
    'fine_hits01':'0b71c200745908697be033ba58b42657fddd57d8dee46765e616181deb82e2e4',
    'fine_extra01':'21696c5c651cc5caf4f576b41038af787877cf9e06a218fa412bfed6684c3f8f'}
CODE=Path(__file__)


def candidate(t,o):
    assert not o['site']['failed'] and o['site']['distance']>=1.3
    assert o['base']['points']==t['options'][0]['base']['points']
    assert not any(location(x['site']['xyz'])==location(o['site']['xyz'])
                   for x in t['options'] if x['arm'] in ('original','random'))
    return dict(o,metrics=metrics(o))


def preference(o,original=None):
    m=o['metrics']
    extra=(o['alt']['length']-o['base']['length']) if o['alt'] else 0.
    return (strong(m),m['confirmed'],m.get('material',False),m['hit'],
            m['saved_m'] or 0.,-extra,m['gap_m'] or 0.,-o['site']['rank'])


def assign(data,options,final):
    floors=defaultdict(dict)
    selected,unmatched={},[]
    for n,t in data.items():
        original=t['options'][0]
        assert trial.known(original)
        floors[t['floor']][str(n)]=[original,*options[n]]
    for k,rows in floors.items():
        try:
            matched=assign_unique(k,rows,known=trial.known if final else lambda x:metrics(x)['confirmed'],
                                 meaningful=lambda o:strong(metrics(o)),rank=preference)
        except ValueError as exc:
            unmatched.append(dict(floor=k,numbers=list(rows),reason=str(exc)))
            continue
        selected.update({int(n):v for n,v in matched.items()})
    return selected,unmatched


def previous(root,data):
    out=defaultdict(list)
    ids={t['id']:n for n,t in data.items()}
    checks={}
    for arch,pin in ARCHIVES.items():
        checks[PARENT/(STEM+arch)]=pin
    for name in ('recheck*','pick*'):
        for d in root.glob(name):
            if (d/'verified.json').exists():
                checks[d]=load(d/'verified.json')['review']
    shared=root/'shared52'
    if (shared/'verified.json').is_file():
        checks[shared]=load(shared/'verified.json')['review']
    for d,pin in checks.items():
        folder=d/'review'
        m=load(checked(folder/'manifest.json',pin))
        v=load(checked(folder/'view.json',m['view']))
        assert v['summary']==load(checked(folder/'summary.json',m['summary']))
        assert v['summary']['stage']=='final' and v['summary']['step']==.02
        cases={x['id']:x for x in v['summary']['cases']}
        for t in v['tasks']:
            n=ids[t['id']]
            first,o=t['options']
            assert first['site']['xyz']==data[n]['options'][0]['site']['xyz']
            assert metrics(first)==cases[t['id']]['original_2cm']
            assert metrics(o)==cases[t['id']]['selected_2cm']
            if n in LOCKED:
                assert strong(metrics(o)) and o['site']['rank']==LOCKED[n]
            out[n].append(dict(candidate(data[n],o),receipt=pin,folder=d.name))
    assert all(len(out[n])==1 for n in LOCKED)
    assert all(len({o['site']['rank'] for o in opts})==len(opts) for opts in out.values())
    return out


def full5(root,data):
    src=root/'dense'
    m=load(src/'plan.json')
    assert m['commit']==commit() and m['driver']==digest(DENSE_CODE) and m['pool']==POOL
    p=load(checked(root/'sparse/pool.json',POOL))
    assert digest(POOL_CODE)==p['driver']
    scores=load(checked(root/'sparse/rank2.json',m['rank']))['scores']
    cache=Signals(root/'sparse',p)
    opts=defaultdict(list)
    for k,nums in m['jobs'].items():
        db,u=cache.field(k)
        r=load(src/(k+'.json'))
        assert r['plan']==digest(src/'plan.json') and r['field']==sha256(db.tobytes()+u.tobytes()).hexdigest()
        assert set(r['options'])==set(nums)
        for n in nums:
            o=candidate(data[int(n)],r['options'][n])
            assert o['site']==p['jobs'][k]['site']
            opts[int(n)].append(dict(o,sparse=scores[n][k]))
    cache.conn.close()
    assert len(opts)==13 and all(len(x)==2 for x in opts.values())
    return opts


def summary(selected):
    return {str(n):dict(metrics=metrics(o),ap=o['site']['rank'],known=trial.known(o),
            kind=o['kind'],extra_m=(o['alt']['length']-o['base']['length']) if o['alt'] else None,
            receipt=o.get('receipt'),folder=o.get('folder')) for n,o in sorted(selected.items())}


def eligible(data,opts):
    # The 5 cm comparison can retain earlier verified proposals. The random control stays separate.
    allowed=defaultdict(list)
    for n,t in data.items():
        retained=t['options'][t['selected']]
        if n in LOCKED:
            assert retained['site']['rank']==LOCKED[n]
            allowed[n]=[retained]
        else:
            assert retained['arm']=='geometry'
            allowed[n]=[*opts[n],candidate(t,retained)]
    match,missing=assign(data,allowed,False)
    assert not missing and len(match)==20
    return match


def report(root,rd):
    data=view20()
    prior=previous(root,data)
    if rd==0:
        print('verified',sorted(prior),'matched',sorted(assign(data,prior,True)[0]))
        print('archive',[(n,[(o['site']['rank'],strong(o['metrics'])) for o in v])
                         for n,v in sorted(prior.items())])
        return
    assert all((root/f'recheck{n:02d}/verified.json').is_file() for n in RECHECK)
    shared=(root/'shared52/final/plan.json').is_file()
    if rd>1:
        if shared:
            assert (root/'shared52/verified.json').is_file(), 'shared AP 52 still running'
        wave=load(root/f'wave{rd-1}.json')
        assert all((root/f'pick{rd-1}_{n:02d}/verified.json').is_file() for n in wave['queue'])
    opts=full5(root,data)
    assert all(any(o['site']['rank']==r for o in prior[n]) for n,(_,r) in RECHECK.items())
    screen=eligible(data,opts)
    matched,missing=assign(data,prior,True)
    base={}
    for n,t in data.items():
        k,i=t['floor'],t['row']
        old=trial.old(k)['rows'][i]
        assert old['base']['points']==t['options'][0]['base']['points'] and trial.known(old)
        base[n]=strong(metrics(old))
    assert len(base)==20 and sum(base.values())==3
    five=[n for n,o in screen.items() if strong(metrics(o))]
    hits=[n for n,o in matched.items() if strong(metrics(o))]
    protected=set(hits)|set(LOCKED)
    print('retained or matched strict',sorted(protected))
    assert all(trial.known(o) for o in matched.values())
    print('5cm strict',sorted(five),'loose',sum(metrics(o)['hit'] for o in screen.values()))
    print('2cm',sorted(hits),'matched',len(matched),'unmatched',missing)
    result=dict(commit=commit(),driver=digest(CODE),pool=POOL,dense=digest(root/'dense/plan.json'),
                screen=summary(screen),known2=summary(matched),unmatched=missing,source=ARCHIVES,
                old_targets=[n for n,v in base.items() if v],strict5=sorted(five),strict2=sorted(hits),
                loss=[n for n,v in base.items() if v and n in matched and n not in hits],
                gain=[n for n in hits if not base[n]],model_revision=None,release=False)
    if rd==3:
        write(root/'result.json',result)
        return
    # One additional 2 cm trial per task per wave. Stop optional retries at ten
    # if every row has a confirmed alternative and there is no position conflict.
    occupied=defaultdict(set)
    for n in protected:
        site=(matched[n] if n in matched else prior[n][0])['site']
        occupied[data[n]['floor']].add(location(site['xyz']))
    waiting=[]
    for n,options in opts.items():
        got=matched.get(n)
        if shared and n in (4,5):
            # 05 already used its other slot on AP 24. 04 can check AP 35 as well.
            if n==4 and rd==1:
                fallback,=(o for o in options if o['site']['rank']==35)
                waiting.append((4,[fallback]))
            continue
        if n in protected or (got and len(hits)>=10 and metrics(got)['confirmed']):
            continue
        if sum(o['folder'].startswith(('pick','recheck')) for o in prior[n])>=2:
            continue
        seen={location(o['site']['xyz']) for o in prior[n]}
        candidates=[o for o in options if location(o['site']['xyz']) not in seen]
        # Keep the two shortlisted fields as primary choices. If neither can provide
        # a usable path, retain the already screened compliant fallback.
        if not any(metrics(o)['confirmed'] for o in candidates) and not any(metrics(o)['confirmed'] for o in prior[n]):
            fallback=screen[n]
            if location(fallback['site']['xyz']) not in seen:
                candidates.append(fallback)
        if candidates:
            waiting.append((n,sorted(candidates,key=preference,reverse=True)))
    picks={}
    for n,options in sorted(waiting,key=lambda item:(not strong(metrics(item[1][0])),
                                                    len(item[1]),item[0])):
        floor=data[n]['floor']
        o=next((o for o in options if location(o['site']['xyz']) not in occupied[floor]),options[0])
        occupied[floor].add(location(o['site']['xyz']))
        picks[n]=o
    order=sorted(picks,key=lambda n:(preference(picks[n]),-n),reverse=True)
    path=root/f'wave{rd}.json'
    result.update(queue=order,picks=summary(picks))
    assert not path.exists()
    write(path,result)
    for n in order:
        t=data[n]
        dest=root/f'pick{rd}_{n:02d}'
        prepare(dest,t,t['options'][0],picks[n],path,digest(path),'bounded 2 cm development audit')
    print('wave',rd,order,digest(path),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('root',type=Path)
    cli.add_argument('wave',type=int,choices=(0,1,2,3))
    cli.add_argument('--verify',type=int,choices=range(1,21))
    a=cli.parse_args()
    r=a.root.resolve()
    require(__debug__ and r.parent==PARENT and commit()==PILOT_VERSION and
            digest(trial.CODE)==DRIVER,'unexpected checkout')
    if a.verify:
        check(r/f'pick{a.wave}_{a.verify:02d}')
    else:
        report(r,a.wave)
