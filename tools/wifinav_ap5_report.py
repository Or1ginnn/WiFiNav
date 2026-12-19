"""Package verified floor results for an offline, local comparison."""
from collections import Counter
import csv
from pathlib import Path
import sys
import numpy as np
from wifinav_ap5_solve import PIN, checked, load, digest, write, commit, select, stats, check_pair
from wifinav_ap5 import STEP, CHANGED
from wifinav_link_report import compact
from wifinav_site_report import pack


def layers(arrays):
    xy = arrays[0]['xyz'][:,::2]
    origin = xy.min(axis=0)
    ij = np.rint((xy-origin)/STEP).astype(int)[:,::-1]
    assert np.max(np.abs(xy-origin-ij[:,::-1]*STEP))<1.e-6
    mask = np.zeros(ij.max(axis=0)+1,bool)
    mask[tuple(ij.T)] = True
    ix = np.argsort(np.ravel_multi_index(tuple(ij.T),mask.shape))
    assert mask.sum()==len(xy)
    result = []
    for a in arrays:
        assert np.array_equal(a['xyz'],arrays[0]['xyz'])
        v = a['clean'][ix]
        assert np.isfinite(v).all() and np.max(abs(v))<3276
        result.append(dict(db=pack(np.rint(v*10).astype('<i2')),weak=pack(np.packbits(v<-75)),
                           uncertain=pack(np.packbits(a['uncertain'][ix]))))
    result[0].update(shape=list(mask.shape),origin=origin.tolist(),mask=pack(np.packbits(mask)),step=STEP)
    return result


def totals(floors):
    report = {}
    for j,key in enumerate(['original','previous','shadow','selected']):
        rows = [v[j if j<3 else f['choice']] for f in floors.values() for v in f['rows'].values()]
        gaps = [r['max_gap'] for r in rows if r['kind'] in CHANGED]
        report[key] = dict(stats(rows),under5=sum(x<.05 for x in gaps),
                           under20=sum(x<.20 for x in gaps),reasons=dict(Counter(t['reason'] for t in rows if t['kind']=='unknown')))
    pairs = [(v[0],v[f['choice']]) for f in floors.values() for v in f['rows'].values()]
    both = [(a,b) for a,b in pairs if a['alt'] and b['alt']]
    def changed(x):
        return x['kind'] in CHANGED
    report['pairs'] = dict(both=len(both),swaps=sum(f['choice']>0 for f in floors.values()),
        upper=sum(max(s['changed'] for s in f['stats']) for f in floors.values()),
        new=sum(not changed(a) and changed(b) for a,b in both),
        lost=sum(changed(a) and not changed(b) for a,b in both),
        newly_verified=sum(not a['alt'] and changed(b) for a,b in pairs),
        now_missing=sum(changed(a) and not b['alt'] for a,b in pairs),
        base_weak=[sum(r[j]['base']['exposed'] for r in both) for j in range(2)],
        opt_weak=[sum(r[j]['alt']['exposed'] for r in both) for j in range(2)],
        opt_m=[sum(r[j]['alt']['length'] for r in both) for j in range(2)],
        coverage=[sum(f['coverage'][f['choice'] if j else 0]*f['n'] for f in floors.values())
                  /sum(f['n'] for f in floors.values()) for j in range(2)])
    p = report['pairs']
    assert report['selected']['changed']-report['original']['changed']==p['new']-p['lost']+p['newly_verified']-p['now_missing']
    return report


def export(root,dest,out,pin):
    plan = load(checked(root/'plan.json',PIN))
    m = load(checked(dest/'manifest.json',pin))
    protocol = load(checked(dest/'protocol.json',m['protocol']))
    assert protocol['plan']==PIN and len(m['selected'])==11
    data,flat = {},[]
    for k,j in m['selected'].items():
        items,arrays = [],[]
        for a in range(3):
            key = f'{k}.{a}'
            r = load(checked(dest/(key+'.json'),m['files'][key]))
            assert r['job']==next(v for v in plan['jobs'] if v['key']==key)
            assert r['plan']==PIN and stats(r['rows'])==r['stats']
            check_pair(items[0]['rows'] if items else r['rows'],r['rows'])
            with np.load(checked(dest/(key+'.npz'),r['signal'])) as z:
                arrays.append(dict(z))
            items.append(r)
        table = [v['stats'] for v in items]
        assert j==select(table)
        rows = {}
        sites = [v['job']['site'] for v in items]
        for i in items[0]['rows']:
            options = [v['rows'][i] for v in items]
            for slot,v in enumerate(options):
                flat.append([k,i,v['cat'],sites[slot]['rank'],slot,slot==j,v['kind'],v['reason'],
                             v['base']['verdict'],v['kind'] in CHANGED,
                             *[(a or {}).get(c) for a in [v['base'],v['alt']]
                               for c in ('length','exposed','high','cost')]])
            rows[i] = options
        data[k] = dict(sites=sites,stats=table,choice=j,rows=rows,maps=layers(arrays),
                       n=items[0]['job']['n'],coverage=[v['coverage'] for v in items])
        print(k,j,sites[j]['rank'],[x['changed'] for x in table])
    assert len(flat)==402
    report = totals(data)
    for floor in data.values():
        for options in floor['rows'].values():
            for v in options:
                for a in (v['base'],v['alt']):
                    if a:
                        a['points'] = compact(a['points'])
                del v['native']
    out.mkdir()
    with (out/'tasks.csv').open('x',encoding='utf-8-sig',newline='') as f:
        c = csv.writer(f)
        c.writerow(['floor','source_row','category','AP','slot','selected','kind','reason',
                    'short_verdict','changed','short_m','short_weak_m','short_peak_upper_m','short_cost',
                    'opt_m','opt_weak_m','opt_peak_upper_m','opt_cost'])
        c.writerows(flat)
    write(out/'view.json',dict(report=report,floors=data))
    write(out/'manifest.json',dict(commit=commit(),plan=PIN,solve=pin,protocol=protocol,
          report=report,files={n:digest(out/n) for n in ['view.json','tasks.csv']}))
    print(report)
    print(digest(out/'manifest.json'))


def local(folder,pin):
    m = load(checked(folder/'manifest.json',pin))
    for name,h in m['files'].items():
        checked(folder/name,h)
    src = (folder/'view.json').read_text(encoding='utf8').replace('<',r'\u003c')
    page = Path(__file__).with_suffix('.html.in').read_text(encoding='utf8')
    assert page.count('@@DATA@@')==1
    with (folder/'index.html').open('x',encoding='utf8') as f:
        f.write(page.replace('@@DATA@@',src))


if __name__=='__main__':
    mode,*paths,pin=sys.argv[1:]
    {'export':export,'local':local}[mode](*map(Path,paths),pin)
