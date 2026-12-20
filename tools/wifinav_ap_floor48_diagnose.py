"""Read-only post-run replay of the pre-existing 5 cm map subset on verified 2 cm fields."""
import sqlite3
from pathlib import Path
import sys
from wifinav_ap_floor48_run import h, shared, inputs, locked, load, digest, previous, compare


def diagnose(root):
    p,c = inputs(root)
    f = locked(root,p)
    report = load(root/'report.json')
    cache = h.pool.Signals.__new__(h.pool.Signals)
    cache.pin,cache.p,cache.grid = digest(root/'fine/pool.json'),f,h.sources()[0]
    assert cache.pin == report['pool']
    cache.rxdir,cache.fields = h.BASE/'grids',{}
    cache.conn = sqlite3.connect('file:'+str(root/'fine/blocks.sqlite')+'?mode=ro',uri=True)
    old = previous('fine')['rows']
    rows,reason = {},{}
    try:
        for k,b in p['floors'].items():
            available = dict(old[k])
            for key,j in f['jobs'].items():
                if j['floor']!=k:
                    continue
                ans = h.solve_field(cache,key,[k+':'+i for i in b['lines']])
                assert ans['field']==report['fields'][key]
                site = key.rsplit('.',1)[1]
                for n,r in ans['options'].items():
                    if f['choices'][k][-1]['picks'][n.split(':')[1]]==site:
                        assert shared.compact(r)==report['rows'][n]['expanded']
                        if not r['alt']:
                            reason[n] = r['reason']
                available[site] = {n.split(':')[1]:shared.compact(x) for n,x in ans['options'].items()}
            for i,r in h.old(k)['rows'].items():
                if f['choices'][k][-1]['picks'][i]==b['anchor'] and not r['alt']:
                    reason[k+':'+i] = r['reason']
            picks = c['choices'][k][-1]['picks']
            assert set(picks.values())<=set(available)
            for i,s in picks.items():
                n = k+':'+i
                rows[n] = dict(original=report['rows'][n]['original'],small=report['rows'][n]['small'],
                               expanded=available[s][i])
    finally:
        cache.conn.close()
    comparison = compare(rows)
    assert len(rows)==22
    result = dict(report=digest(root/'report.json'),cached=digest(root/'cached.json'),reason=reason,
                  cached_2cm={n:v['expanded'] for n,v in rows.items()},stats=comparison['summary']['expanded'])
    print('replay',shared.save(root/'diagnosis.json',result),result['stats'],reason,flush=True)


if __name__=='__main__':
    root = Path(sys.argv[1]).resolve()
    assert __debug__ and root.parent==shared.ROOT and root.name.startswith('wifinav_ap_floor48_')
    diagnose(root)
