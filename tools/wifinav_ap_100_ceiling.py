"""Hindsight diagnostic only. Re-solve every task at the already locked sites, without new RF data."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sqlite3
import sys

from wifinav_ap_100 import check_root, ORIG, prior22, shared, h, checked, digest, load
from wifinav_ap_100_run import locked, protocol
from wifinav_ap_floor48_run import inputs as old_inputs, locked as old_locked

FINAL = 'f3b1b4e98ccaefb4d1364ebce38b1e29679a07026a8a991718256df5d4c26c82'


def replay(args):
    root, key, names, pin, field = args
    cache = h.pool.Signals.__new__(h.pool.Signals)
    cache.pin = pin
    cache.p = load(checked(root/'fine/pool.json',pin))
    cache.grid = h.sources()[0]
    cache.rxdir,cache.fields = h.BASE/'grids',{}
    cache.conn = sqlite3.connect('file:'+str(root/'fine/blocks.sqlite')+'?mode=ro',uri=True)
    try:
        result = h.solve_field(cache,key,names)
        assert result['field']==field and set(result['options'])==set(names)
        print('verified',key,len(names),flush=True)
        return key,{n:shared.compact(r) for n,r in result['options'].items()}
    finally:
        cache.conn.close()


def evaluate(root):
    report = load(checked(root/'report.json',FINAL))
    prior,_ = prior22()
    pilot,_ = old_inputs(ORIG)
    frozen = locked(root,protocol(root))
    assert report['fine']==digest(root/'fine/pool.json')
    assert report['prior']==digest(ORIG/'report.json')
    jobs,sites,split,rows = [],{},{},{}
    for path,plan,proof,name in ((ORIG,old_locked(ORIG,pilot),prior,'pilot'),(root,frozen,report,'new')):
        pin = digest(path/'fine/pool.json')
        assert set(proof['fields'])==set(plan['jobs'])
        for k,options in plan['choices'].items():
            use = options[-1]
            keys = sites[k] = use['sites']
            assert 1<=len(keys)<=3
            split[k] = name
            ids = [k+':'+i for i in use['picks']]
            for n in ids:
                original = report['rows'][n]['original']
                assert str(original['ap'])==keys[0]
                rows[n] = {keys[0]:original}
            for site in keys[1:]:
                key = k+'.'+site
                jobs.append((path,key,ids,pin,proof['fields'][key]))
    assert len(rows)==len(report['rows'])==100 and len(jobs)==13
    with ProcessPoolExecutor(max_workers=6) as pool:
        for key,options in pool.map(replay,jobs):
            site = key.rsplit('.',1)[1]
            for n,r in options.items():
                assert str(r['ap'])==site
                rows[n][site] = r
    evidence = {}
    for n,options in rows.items():
        k = n.split(':')[0]
        assert set(options)==set(sites[k])
        record = report['rows'][n]
        for arm in ('expanded','safe'):
            r = record[arm]
            assert options[str(r['ap'])]==r
        hits = [s for s,r in options.items() if r['strict']]
        effective = record['safe']['strict']
        assert not effective or hits
        evidence[n] = dict(group=split[k],floor=k,hits=hits,actual=effective,
                           recoverable=bool(hits) and not effective)
    summary = {}
    for key in ['total','pilot','new',*sorted(sites)]:
        batch = {n:r for n,r in evidence.items() if key in ('total',r['group'],r['floor'])}
        summary[key] = dict(n=len(batch),actual=sum(r['actual'] for r in batch.values()),
                            ceiling=sum(bool(r['hits']) for r in batch.values()),
                            recoverable=sorted(n for n,r in batch.items() if r['recoverable']))
    assert summary['total']['actual']==report['summary']['safe']['count']
    out = dict(report=FINAL,diagnostic_only=True,summary=summary,rows=evidence)
    print('ceiling',shared.save(root/'ceiling.json',out),summary['total'],flush=True)


if __name__=='__main__':
    path = Path(sys.argv[1]).resolve()
    check_root(path)
    evaluate(path)
