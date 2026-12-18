"""Build the local, standalone Train AP review. No geometry or signal data in Git."""
import base64
import csv
import json
from pathlib import Path
import sys

import numpy as np
from wifinav_grid2 import ROOT, checked, load, digest
from wifinav_trade_review import summary
from wifinav_trade_sites import select, stats
from wifinav_link import CLEAN, PREV, collect, grid_at, RADIO, SPEC, merge, digest, write, commit, SRC
from wifinav_link_retry import verify

DEST = ROOT/'runtime/reports/wifinav_link_20261217'


def geometry():
    src = PREV
    cfg = load(checked(src/'summary.json', CLEAN))
    return {(data['key'], r['row']):r for name,h in cfg['files'].items()
            for data in [load(checked(src/name,h))] for r in data['rows']}


def compact(points):
    # Round display coordinates only. Preserve bends and endpoint alignment.
    a = np.rint(np.asarray(points)*10000).astype(np.int64)
    d = np.diff(a,axis=0)
    keep = np.any(d[1:]!=d[:-1],axis=1)
    return (a[np.r_[True,keep,True]]/10000).tolist()


def save(doc, path):
    data = json.dumps(doc,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    page = Path(__file__).with_suffix('.html.in').read_text(encoding='utf-8')
    assert page.count('@@DATA@@') == 1
    tmp = path.with_suffix('.part')
    tmp.write_text(page.replace('@@DATA@@',data),encoding='utf-8')
    tmp.replace(path)


def inspect(doc, old):
    csvrows = []
    for key,f in doc['floors'].items():
        arms = f['arms']
        assert f['selected']=='AB'[select({i:arms[k]['stats'] for i,k in enumerate(sorted(arms))})]
        f['previous'] = {}
        for arm, entry in arms.items():
            g = entry['grid']
            assert entry['site']==g['site'] and g['n']==len(base64.b64decode(g['db']))//2
            for label,n in [('mask',g['n']),('invalid',g['unresolved'])]:
                assert np.unpackbits(np.frombuffer(base64.b64decode(g[label]),np.uint8)).sum()==n
            assert summary(list(entry['rows'].values()))==entry['stats_tasks']
            for row,r in entry['rows'].items():
                prev = old[key,int(row)]
                assert prev['cat']==r['cat'] and prev['near']==r['native']
                if arm=='A' and prev['channel']:
                    f['previous'][row] = compact(prev['channel']['points'])
                metrics = []
                for what in ('base','alt'):
                    v = r[what]
                    if not v:
                        metrics.extend(['']*5)
                        continue
                    assert [v['points'][0],v['points'][-1]]==[prev['start'],prev['stop']]
                    if what=='alt':
                        assert v['high']<=min(2,r['base']['high'])+1.e-9
                        assert not v['uncertain'] and v['length']>=r['base']['length']-1.e-7
                    metrics.extend(v[k] for k in ('length','exposed','peak','min_db','cost'))
                    v['points'] = compact(v['points'])
                assert bool(r['alt']) == (r['kind'] not in ('over','unknown'))
                csvrows.append([key,r['number'],row,r['cat'],arm,int(arm==f['selected']),
                    g['site']['index'],*g['site']['xyz'],g['height'],r['kind'],r['reason'],
                    int(r['obvious']),int(r['material']),*metrics])
    assert len(old)==488 and sum(len(f['previous']) for f in doc['floors'].values())==263
    assert len(csvrows)==814 and sum(r[5] for r in csvrows)==488
    return csvrows


def verify_receivers(out,doc):
    cfg = load(checked(out.parent/'radio01/plan.json',RADIO))
    assert digest(out/'protocol.json')==doc['protocol']
    assert digest(out/'freeze.json')==doc['freeze']
    assert load(out/'protocol.json')['spec']==SPEC
    for name,sha in doc['files'].items():
        checked(out/'map'/name,sha)
    for name,sha in doc['tasks'].items():
        checked(out/'tasks'/name,sha)
    for key,f in doc['floors'].items():
        z = grid_at(key)
        for arm,entry in f['arms'].items():
            j = entry['j']
            assert cfg['jobs'][j]['arm']==arm and cfg['jobs'][j]['job']['key']==key
            assert cfg['jobs'][j]['job']['site']==entry['site']
            db,u,receipts = collect(out.parent/'radio01',j,z)
            original = load(checked(out/'map'/f'field{j}.json',entry['field']))
            assert list(receipts)==original['receipts'] and entry['grid']==original['field']
            grid = entry['grid']
            def bits(k):
                return np.unpackbits(np.frombuffer(base64.b64decode(grid[k]),np.uint8))
            ix = np.flatnonzero(bits('mask'))
            rc = np.transpose(np.unravel_index(ix,grid['shape']))
            coords = rc[:,::-1]*.02 + grid['origin']
            xy = z['xyz'][:,::2]
            order = np.lexsort((xy[:,0],xy[:,1]))
            assert np.max(abs(xy[order]-coords)) < .00001
            data = np.frombuffer(base64.b64decode(grid['db']),'<i2')/100
            assert np.max(abs(db[order]-data)) <= .0050001
            for k,v in [('invalid',u),('weak',db < -75),('covered',db >= -67)]:
                assert np.array_equal(bits(k)[:len(order)],v[order])
            rows,_ = merge(out,'tasks',j,2)
            assert rows==entry['rows']
            pairs,_ = merge(out,'map',j,2)
            assert stats(list(pairs.values()))==entry['stats']
            for row in rows.values():
                if not row['alt']:
                    continue
                a,b = row['base'],row['alt']
                assert b['verdict']=='pass'
                if a['verdict']=='pass':
                    assert b['cost']<=a['cost']+1.e-7
                assert (a['points']==b['points']) == (row['kind']=='same')
                assert not row['obvious'] or (row['kind']=='channel' and a['low']>2.05 and b['high']<=1.95)
    for label,which in [('original','A'),('trial','B'),('selected',None)]:
        seq=[r for f in doc['floors'].values() for r in f['arms'].get(which or f['selected'],f['arms']['A'])['rows'].values()]
        assert all(doc['counts'][label][k]==v for k,v in summary(seq).items())
        assert len(seq)==488


def prepare(out,dest):
    verify(out.parent/'radio01')
    doc = load(out/'review.json')
    verify_receivers(out,doc)
    csvrows = inspect(doc,geometry())
    from collections import Counter
    extra = load(checked(out.parent/'corridor.json','31d3c3d45ca407a20b287cf93779014a39bb50a9e27386373ce65fc2cfb0af9c'))
    assert extra['review']==digest(out/'review.json')
    bands = Counter()
    from scipy.spatial import cKDTree
    from wifinav_link import inputs, attach, evidence, TIE
    for key,f in doc['floors'].items():
        z = grid_at(key)
        tree = cKDTree(z['xyz'][:,::2])
        _,g,fid,_ = inputs(key)
        src = {str(t['source_row']):np.asarray(t['native']) for t in g['tasks'] if t['floor']==fid}
        for k,a in f['arms'].items():
            db,u,_ = collect(out.parent/'radio01',a['j'],z)
            cases = extra['cases'].get(str(a['j']),{})
            for i,r in a['rows'].items():
                ok = bool(r['alt']) and r['base']['verdict']=='fail'
                assert (i in cases)==ok
                if not ok:
                    continue
                ex = cases[i]
                if k==f['selected']:
                    bands[ex['kind']]+=1
                if 'points' in ex:
                    assert ex['bound']<=.5 and ex['peak']<=2.+1.e-9
                    p,_,_ = attach(z['p'],z['ij'],src[i])
                    ix=np.flatnonzero(np.isfinite(p).all(axis=1))
                    d,ids=cKDTree(p[ix,::2]).query(ex['points'])
                    assert d.max()==0
                    v=evidence(p,ix[ids].tolist(),tree,db,u)
                    v.pop('line')
                    assert abs(v['length']-ex['length'])<TIE and abs(v['high']-ex['peak'])<TIE
                    assert v['verdict']=='pass' and (v['uncertain'] or v['cost']+TIE>=r['alt']['cost'])
                    ex['score']=v
                    ex['points']=compact(ex['points'])
                    assert ex['points'][0]==r['base']['points'][0] and ex['points'][-1]==r['base']['points'][-1]
                r['band']=ex
    assert sum(bands.values())==doc['counts']['selected']['rescued']
    doc['band']=bands
    print('band',bands,flush=True)
    dest.mkdir()
    with (dest/'tasks.csv').open('w',encoding='utf-8-sig',newline='') as fh:
        writer = csv.writer(fh)
        writer.writerow(['楼层','层内号','源行','类别','布局','本轮保留','点位ID','X','地面Y','Z',
            '安装高度m','路线分类','待查原因','严格换通道达标','实质收益']+
            [k+s for k in ('几何','通信') for s in ('路长m','累计严重弱段m','最长段m','最低dBm','代价')])
        writer.writerows(csvrows)
    write(dest/'display.json',doc)
    write(dest/'receipt.json',dict(commit=commit(),code=digest(Path(__file__)),
          review=digest(out/'review.json'),display=digest(dest/'display.json'),csv=digest(dest/'tasks.csv')))
    print(len(csvrows),digest(dest/'receipt.json'))


def local(pin):
    receipt=load(checked(DEST/'receipt.json',pin))
    assert receipt['code']==digest(Path(__file__))
    checked(DEST/'tasks.csv',receipt['csv'])
    save(load(checked(DEST/'display.json',receipt['display'])),DEST/'index.html')
    print(digest(DEST/'index.html'))


if __name__=='__main__':
    if sys.argv[1]=='prepare':
        prepare(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        local(sys.argv[1])
