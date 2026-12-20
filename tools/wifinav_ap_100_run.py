"""Shared floor AP scoring for the 78 additional tasks, combined with the frozen 22."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np

from wifinav_ap_100 import (check_root, read, signals, solve, start, prior22, shared, h, RULE,
                             REPORT, SELECTION, checked, digest, load)
from wifinav_ap_100_queue import execute
from wifinav_ap_floor48_run import fill, rank
from wifinav_ap_floor48_score import compare

PLAN = '8c0bd5fc78ca6085e61c0fbfa3a7c1e082a81c8cfa97d1b0e74932056098c2f0'
BASE = '3641185062dfb467f7bce4367e14b154820b03e35c6db8a869d25499a13bcd10'


def protocol(root):
    p,pin = read(root)
    assert pin==PLAN
    return p


def original(root):
    data = load(checked(root/'original.json',BASE))
    assert data['pool']==PLAN
    return data['rows']


def anchors(root):
    c = load(root/'cached.json')
    assert c['pool']==PLAN
    return c


def replay(cache,c,k):
    b = cache.p['floors'][k]
    result = rank(cache,c,k,b)
    # The earlier shared function returns its historical run identifiers.
    # Never use those identifiers for these new data.
    result.update(pool=PLAN,cache=digest(cache.dest.parent/'cached.json'))
    assert len(result['new'])==RULE['new_maps']
    assert set(result['scores'])==set(b['lines'])
    assert all(set(r)==set(b['order']) for r in result['scores'].values())
    return result


def proof(root,k):
    result = load(root/'screen'/(k+'.rank.json'))
    assert result['pool']==PLAN and result['cache']==digest(root/'cached.json') and result['floor']==k
    return result


def fine_jobs(p,screen):
    jobs = {}
    for k,b in p['floors'].items():
        choices = shared.choose(screen['rows'][k],b['anchor'])
        assert choices==screen['choices'][k]
        sites = choices[-1]['sites']
        assert sites[0]==b['anchor'] and len(sites)<=3
        for s in sites[1:]:
            key = k+'.'+s
            jobs[key] = dict(p['jobs'][key],n=b['n2'],rx=b['rx2'])
    return jobs


def locked(root,p):
    f = load(root/'fine/pool.json')
    screen = load(checked(root/'screen.json',f['screen']))
    assert screen['pool']==PLAN and screen['cache']==digest(root/'cached.json')
    assert f['jobs']==fine_jobs(p,screen) and f['rule']==RULE and f['spec']==p['spec']
    assert not f['cache'] and f['choices']==screen['choices']
    return f


def schedule(root,p,stage):
    if stage=='line':
        # Interleave floors so early progression can be checked on each floor.
        return {j:j for group in zip(*(p['floors'][k]['order'] for k in SELECTION)) for j in group}
    if stage=='side':
        return {k:k for k in sorted(SELECTION,key=lambda k:-SELECTION[k][0])}
    if stage=='dense':
        return {j:j for k in SELECTION for j in proof(root,k)['new']}
    if stage=='fine':
        jobs = locked(root,p)['jobs']
        # Each job slice is an integral number of original 1024-point receiver blocks.
        return {j+'@'+str(i):(j,i) for i in range(0,max((r['n'] for r in jobs.values()),default=0),4096)
                for j,r in sorted(jobs.items()) if i<r['n']}
    raise ValueError(stage)


def process(root,stage,verify):
    p = protocol(root)
    queue = schedule(root,p,stage)
    plan = locked(root,p) if stage=='fine' else p
    pin = digest(root/'fine/pool.json') if stage=='fine' else PLAN
    pin = sha256(json.dumps([pin,stage,list(queue)]).encode()).hexdigest()
    if verify or not queue:
        return execute(root,stage,pin,list(queue),None,verify=True)
    start()
    cache = signals(root,plan,'fine' if stage=='fine' else 'screen')
    def run(unit):
        if stage=='side':
            c = anchors(root)
            data = replay(cache,c,unit)
            shared.save(root/'screen'/(unit+'.rank.json'),data)
            print('nominated',unit,data['new'],flush=True)
            return
        if stage=='fine':
            key,a = queue[unit]
            ix = np.arange(a,min(a+4096,plan['jobs'][key]['n']))
        elif stage=='line':
            key = unit
            b = p['floors'][p['jobs'][key]['floor']]
            ix = np.unique([j for line in b['lines'].values() for j in line['ids']])
        else:
            key = unit
            ix = np.arange(p['jobs'][key]['n'])
        cache.fields.pop(key,None)
        fill(cache,{key:ix},stage)
    try:
        execute(root,stage,pin,list(queue),run)
    finally:
        cache.conn.close()


def strict_cache(root,p,stage):
    cache = signals(root,p,stage)
    def reject(*args):
        raise ValueError('unexpected missing samples during readback')
    cache.fill = reject
    return cache


def validate_rank(root,exact):
    p,c = protocol(root),anchors(root)
    cache = strict_cache(root,p,'screen')
    for k in SELECTION:
        a,b = proof(root,k),replay(cache,c,k)
        if exact:
            assert a==b
        assert a['new']==b['new'] and a['uncovered']==b['uncovered']
    cache.conn.close()
    if exact:
        shared.save(root/'verified.json',{k:digest(root/'screen'/(k+'.rank.json')) for k in SELECTION})


def one(args):
    root,stage,key = args
    p = protocol(root)
    cache = strict_cache(root,locked(root,p) if stage=='fine' else p,stage)
    try:
        rows,pin = solve(cache,key)
        k,s = key.rsplit('.',1)
        assert set(rows)==set(p['floors'][k]['lines'])
        return k,s,rows,pin
    finally:
        cache.conn.close()


def solve_all(root,stage,keys):
    table,pins = {k:{} for k in SELECTION},{}
    with ProcessPoolExecutor(6) as pool:
        for k,s,rows,pin in pool.map(one,[(root,stage,j) for j in keys]):
            table[k][s] = rows
            pins[k+'.'+s] = pin
            print('verified',stage,k,s,len(rows),sum(x['strict'] for x in rows.values()),flush=True)
    return table,pins


def freeze(root):
    p,c = protocol(root),anchors(root)
    assert load(root/'verified.json')=={k:digest(root/'screen'/(k+'.rank.json')) for k in SELECTION}
    validate_rank(root,False)
    keys = [k+'.'+b['anchor'] for k,b in p['floors'].items()]+list(schedule(root,p,'dense'))
    assert len(set(keys))==25
    table,fields = solve_all(root,'screen',keys)
    choices = {}
    for k,b in p['floors'].items():
        s = b['anchor']
        assert table[k][s]==c['rows'][k][s] and fields[k+'.'+s]==c['fields'][k+'.'+s]
        choices[k] = shared.choose(table[k],s)
        print('5cm',k,choices[k][-1]['sites'],choices[k][-1]['score'],flush=True)
    screen = dict(pool=PLAN,cache=digest(root/'cached.json'),fields=fields,rows=table,choices=choices)
    pin = shared.save(root/'screen.json',screen)
    jobs = fine_jobs(p,screen)
    (root/'fine').mkdir(exist_ok=True)
    fpin = shared.save(root/'fine/pool.json',dict(screen=pin,choices=choices,jobs=jobs,cache={},spec=p['spec'],rule=RULE))
    new = sum(a[-1]['score'][1] for a in choices.values())
    old = sum(a[-1]['score'][1] for a in prior22()[1]['choices'].values())
    print('frozen',pin,fpin,'new',new,'/78 total',old+new,'/100 jobs',len(jobs),flush=True)


def report(root):
    p = protocol(root)
    f = locked(root,p)
    table,fields = solve_all(root,'fine',list(f['jobs']))
    old = original(root)
    data = {}
    for k,b in p['floors'].items():
        prior = h.old(k)
        key = k+'.'+b['anchor']
        expected = {i:shared.compact(dict(r,site=p['jobs'][key]['site'])) for i,r in prior['rows'].items()}
        assert old[k]==expected and b['base']==prior['field']
        table[k][b['anchor']] = expected
        for i,s in f['choices'][k][-1]['picks'].items():
            data[k+':'+i] = dict(original=expected[i],expanded=table[k][s][i])
    assert len(data)==78
    previous = prior22()[0]['rows']
    assert not (previous.keys() & data.keys())
    def summarize(batch):
        # Baseline for the expanded cohort is the original position on every floor.
        aligned = {n:dict(original=r['original'],small=r['original'],expanded=r['expanded']) for n,r in batch.items()}
        t = compare(aligned)
        for r in t['rows'].values():
            r.pop('small')
        t['summary'].pop('small')
        return t
    merged = {**previous,**data}
    total = summarize(merged)
    assert len(merged)==100 and not total['summary']['safe']['lost_known']
    assert all(total['rows'][n]['safe']==r['safe'] for n,r in previous.items())
    results = dict(plan=PLAN,prior=REPORT,screen=f['screen'],fine=digest(root/'fine/pool.json'),
                   fields=fields,rows=total['rows'],fallback=total['fallback'],summary=total['summary'],
                   fresh=summarize(data)['summary'],pilot=summarize(previous)['summary'],
                   by_floor={k:summarize({n:r for n,r in merged.items() if n.split(':')[0]==k})['summary']
                             for k in sorted({n.split(':')[0] for n in merged})})
    print('report',shared.save(root/'report.json',results),'total',results['summary']['safe']['count'],
          'new',results['fresh']['safe']['count'],'fallback',len(total['fallback']),flush=True)


if __name__=='__main__':
    root = Path(sys.argv[1]).resolve()
    check_root(root)
    cmd = sys.argv[2]
    if cmd in ('work','verify'):
        process(root,sys.argv[3],cmd=='verify')
    elif cmd=='rank':
        validate_rank(root,True)
    elif cmd=='freeze':
        freeze(root)
    elif cmd=='report':
        report(root)
    else:
        raise ValueError(cmd)
