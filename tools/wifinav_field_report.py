"""Audit a measured discontinuity without resampling the fields or changing the AP."""
import json
from pathlib import Path
import sys
import numpy as np


def neighbours(ij):
    idx = np.full(ij.max(0)+1,-1)
    idx[tuple(ij.T)] = np.arange(len(ij))
    a = np.r_[idx[:-1].ravel(),idx[:,:-1].ravel()]
    b = np.r_[idx[1:].ravel(),idx[:,1:].ravel()]
    mask = (a>=0)&(b>=0)
    return a[mask],b[mask]


def summarize(out):
    def read(name):
        return json.loads((out/name).read_text())
    with np.load(out.parent/'floor/fields.npz') as z:
        pin,model = str(z['field']),str(z['model'])
        db = z['new']
        xyz = z['xyz']
    xy = xyz[:,::2]
    ij = np.rint((xy-xy.min(0))/.02).astype(int)
    with np.load(out/'lines.npz') as geo:
        assert geo['field']==pin and np.array_equal(geo['xyz'],xyz)
        n = (geo['tags']!=-1).sum(1)
        dist = geo['hits']
    aa,bb = neighbours(ij)
    full = abs(db[aa]-db[bb])
    j = full.argmax()
    assert ij[[aa[j],bb[j]]].tolist()==[[376,156],[377,156]]
    geostat = dict(neighbours=len(aa),jump30=int(sum(full>=30)),
                   sameCount30=int(sum((n[aa]==n[bb])&(full>=30))),
                   bothBlocked30=int(sum((n[aa]>0)&(n[bb]>0)&(full>=30))),
                   peak=full[j],hits=[dist[k,:n[k]].tolist() for k in [aa[j],bb[j]]])
    subset = np.flatnonzero((ij[:,0]>=320)&(ij[:,0]<400)&(ij[:,1]>=130)&(ij[:,1]<180))
    a,b = neighbours(ij[subset]-[320,130])
    assert len(subset)==2715 and len(a)==5287
    stats,maps = {},{}
    for key,prefix,parts in [('base','',0),('free','tile-200000-120-2',7),
                             ('joined','weld-tile-200000-120-1',6),('both','weld-tile-200000-120-2',7)]:
        if parts:
            mm = np.full(len(db),np.nan)
            diff = np.full(len(db),-1)
            for i in range(parts):
                with np.load(out/f'{prefix}-{i}-{parts}.npz') as data:
                    ids = data['ids']
                    assert data['model']==model and data['field']==pin
                    assert np.array_equal(ids,np.array_split(subset,parts)[i])
                    mm[ids] = data['db']
                    diff[ids] = data['diff']
            assert np.isfinite(mm[subset]).all() and np.min(diff[subset])>=0
            median = float(np.median(diff[subset]))
        else:
            mm = db
            median = 0.
        vals = mm[subset]
        delta = abs(vals[a]-vals[b])
        stats[key] = dict(weak=int(sum(vals<-75)),jump10=int(sum(delta>=10)),jump30=int(sum(delta>=30)),
                          median=float(np.median(delta)),p95=float(np.percentile(delta,95)),
                          largest=float(delta.max()),medianDiff=median,medianDB=float(np.median(vals)),
                          pair=abs(mm[aa[j]]-mm[bb[j]]))
        maps[key] = vals.round(4).tolist()
    mirror = read('mirror.json')
    assert mirror['field']==pin
    visible = [s['mm'] for s in mirror['rows'] if s['paths']]
    assert visible==list(range(-7,15)) and all(len(s['paths'])<=1 for s in mirror['rows'])
    probe = mirror['rows'][20]['paths'][0]
    scans = {}
    for file in sorted(out.glob('*scan-*.json')):
        meta = read(file.name)
        assert meta['field']==pin and meta['model']==model and meta['grid']==[377,156]
        samples = meta['samples']
        assert [s['mm'] for s in samples]==list(range(-20,21))
        values = np.array([s['db'] for s in samples])
        detected = []
        for s,row in zip(samples,mirror['rows']):
            for path in s['rays']:
                if path['types']==[1] and row['paths']:
                    if np.linalg.norm(np.array(path['vertices'][0])-row['paths'][0]['point'])<1.e-4:
                        detected.append(s['mm'])
        scans[file.stem] = dict(values=values.tolist(),jump=float(abs(np.diff(values)).max()),
                                pair=float(abs(values[20]-values[0])),matches=len(set(detected)))
    np.testing.assert_allclose(np.array(scans['scan-200000-120-0']['values'])[[0,20]],
                               db[[aa[j],bb[j]]],rtol=0,atol=.001)
    report = dict(model=model,field=pin,geometry=geostat,edges=read('edges.json'),triangle=probe,
                  visible=visible,stats=stats,scans=scans,cells=len(subset),pairs=len(a))
    (out/'summary.json').write_text(json.dumps(report,allow_nan=False,indent=2))
    report.update(coords=(ij[subset]-[320,130]).tolist(),maps=maps)
    template = Path(__file__).with_suffix('.html.in').read_text()
    (out/'index.html').write_text(template.replace('__DATA__',json.dumps(report,allow_nan=False)))
    print(geostat)
    for k,x in stats.items():
        print(k,x)
    for k,x in scans.items():
        print(k,round(x['jump'],2),round(x['pair'],2),x['matches'])


if __name__=='__main__':
    summarize(Path(sys.argv[1]))
