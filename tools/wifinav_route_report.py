"""Score the precommitted APs, keep unknowns, and package a local-only viewer."""
import csv
import json
from pathlib import Path
import sys
import numpy as np
from wifinav_route_sites import (records, stats, select, checked, digest, load, write,
                                 commit, read, meta, PANELS, check_pair)
from wifinav_link_report import compact
from wifinav_site_report import pack


def aggregate(data):
    result = {}
    for panel in (*PANELS,'all'):
        total = {}
        for f in data.values():
            s = f['stats'][panel]
            j = f['choice']
            for kind,indexes in [('original',[0]),('prev',[f['prev']]),('selected',[j]),
                                 ('random',[1,2,3] if j else [0])]:
                a = total.setdefault(kind,{})
                for col in s[0]:
                    a[col] = a.get(col,0) + sum(s[z][col] for z in indexes)/len(indexes)
        result[panel] = total
    return result


def layout(root, k, pilot, review):
    xy = read(root/'screen01/geo', k)[1]['rx'][:,::2]
    origin = xy.min(axis=0)
    ij = np.rint((xy-origin)/.1).astype(int)[:,::-1]
    assert np.max(np.abs(xy-origin-ij[:,::-1]*.1)) < 1.e-6
    m = np.zeros(ij.max(axis=0)+1, bool)
    m[tuple(ij.T)] = True
    ix = np.argsort(np.ravel_multi_index(tuple(ij.T),m.shape))
    assert m.sum()==len(ix)
    maps = []
    for i, job in enumerate(pilot['jobs']):
        if job['key']!=k:
            continue
        d = root/'screen01/fresh'/str(i)
        r = load(checked(d/'done.json',review['records'][job['j']]['receipt']))
        with np.load(checked(d/'signals.npz',r['sha'])) as z:
            val = z['clean'][ix]
            assert np.max(abs(val))<3276 and len(maps)==job['j']
            maps.append(dict(db=pack(np.rint(val*10).astype('<i2')),weak=pack(np.packbits(val<-75)),
                             uncertain=pack(np.packbits(z['mask'][ix]))))
    maps[0].update(shape=list(m.shape),mask=pack(np.packbits(m)),origin=origin.tolist())
    return maps


def export(root, dest, out, pin):
    selected = load(checked(dest/'freeze.json',pin))
    checked(dest/'manifest.json',selected['manifest'])
    pilot,review = meta(root)
    data,flat = {},[]
    for k,groups,items in records(dest):
        ref = load(checked(root/'review01'/(k+'.json'),review['files'][k]))
        table = {p:[stats(a['rows'][i] for i in groups if p=='all' or groups[i]==p)
                    for a in items] for p in (*PANELS,'all')}
        j = select(table['design'])
        assert selected['floors'][k]==dict(choice=j,design=table['design'])
        sites = [a['site'] for a in items]
        for a in items:
            check_pair(items[0]['rows'],a['rows'])
        rows = {}
        for i in groups:
            options = [a['rows'][i] for a in items]
            for n,v in enumerate(options):
                a,b = v['base'],v['alt']
                flat.append([k,i,groups[i],v['cat'],sites[n]['rank'],n==j,n==0,
                            v['kind'],v['reason'],a['verdict'],stats([v])['benefit'],
                            *[(r or {}).get(c) for r in (a,b) for c in ('length','exposed','high')]])
                for r in (a,b):
                    if r:
                        r['points'] = compact(r['points'])
                v.pop('native')
            rows[i] = options
        data[k] = dict(stats=table,sites=sites,rows=rows,groups=groups,choice=j,
                       prev=ref['choice'],maps=layout(root,k,pilot,ref))
        print(k,len(rows),j,[v['rank'] for v in sites],
              [[v['benefit'],v['over'],v['unknown']] for v in table['design']])
    report = aggregate(data)
    assert len(data)==11 and len(flat)==536
    out.mkdir()
    with (out/'tasks.csv').open('x',encoding='utf-8-sig',newline='') as f:
        c=csv.writer(f)
        c.writerow(['floor','row','group','category','AP','selected','original','kind','reason',
                    'short_verdict','benefit','short_m','short_weak_m','short_peak_upper_m',
                    'opt_m','opt_weak_m','opt_peak_upper_m'])
        c.writerows(flat)
    write(out/'view.json',dict(report=report,floors=data))
    write(out/'manifest.json',dict(commit=commit(),code=digest(Path(__file__)),freeze=pin,
          report=report,files={n:digest(out/n) for n in ['view.json','tasks.csv']}))
    print(json.dumps(report,ensure_ascii=False))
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
