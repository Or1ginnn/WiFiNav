"""Build an offline viewer for fixed-service RSSI/CSI pilot route pairs."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from wifinav_recovery import peak


def weak(points, step, values):
    """Bracket missing values by all strong / all weak under recovery v2."""
    missing = ~np.isfinite(values)
    low = peak(points, ~missing & (values < -75), step)
    high = peak(points, missing | (values < -75), step)
    if high < low-1e-9:
        raise ValueError('invalid weak-distance bounds')
    flag = None if low <= 2+1e-9 < high else bool(high <= 2+1e-9)
    return [low, high, flag, int(missing.sum())]


def rounded(x):
    return [round(float(v), 3) if np.isfinite(v) else None for v in x]


def leg_data(z, p, idx, matrix):
    ds = z['step'][idx]
    points = np.vstack((z['edge_start'][idx], z['edge_end'][idx][-1]))[:, ::2]
    powers = matrix[idx]
    selected = p['serving'][idx].astype(int)
    through = p['through'][idx, selected].astype(bool)
    valid = p['valid'][idx, selected].astype(bool)
    return dict(length=float(ds.sum()), s=rounded(z['s'][idx]), ap=selected.tolist(),
                repaired=(through & valid).astype(int).tolist(),
                values=[rounded(x) for x in powers.T],
                weak=[weak(points, ds, x) for x in powers.T])


def summarize(root):
    report = json.loads((root/'inputs/manifest.json').read_text())
    rows, data, repair, metrics = [], [], [], []
    links = nvalid = nthrough = 0
    for item in report['pilot']:
        file = item['task'].split(':')[0]+'.npz'
        source = root/'inputs'/file
        if hashlib.sha256(source.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('route manifest mismatch')
        with np.load(source) as z, np.load(root/'packets'/file) as p:
            n, m = z['trend'].shape
            for k in ['aligned_dbm','raw_dbm','through','valid']:
                if p[k].shape!=(n,m):
                    raise ValueError(k)
            for k in ['trend','route','s','step','powers','sites','tx','rx']:
                if k in p and not np.array_equal(p[k],z[k]):
                    raise ValueError('unaligned '+k)
            service = p['serving'].astype(int)
            if service.shape!=(n,) or ((service<0)|(service>=m)).any():
                raise ValueError('invalid serving AP')
            valid = p['valid'].astype(bool)
            fixed = np.arange(n), service
            mat = np.column_stack([z['trend'][fixed],p['raw_dbm'][fixed],
                                   p['aligned_dbm'][fixed],p['rssi20']]).astype(float)
            mat[~valid[fixed],1:3]=np.nan
            legs = [leg_data(z,p,np.flatnonzero(z['route']==j),mat) for j in [0,1]]
            if [len(leg['s']) for leg in legs]!=item['samples']:
                raise ValueError('unexpected route counts')
            data.append(mat)
            repair.extend(p['through'][fixed].astype(bool) & valid[fixed])
            links += n*m
            nvalid += int(valid.sum())
            nthrough += int((p['through'].astype(bool)&valid).sum())
            rows.append(dict(task=item['task'], sites=item['sites'], powers=item['powers'],
                             rescue=item['rescue'], legs=legs))
    x = np.concatenate(data)
    common = np.isfinite(x).all(axis=1)
    for j in [1,2,3]:
        diff = abs(x[common,j]-x[common,0])
        flags = [(leg['weak'][j][2],leg['weak'][0][2]) for row in rows for leg in row['legs']]
        metrics.append(dict(mae=float(diff.mean()) if len(diff) else None,
                            p95=float(np.percentile(diff,95)) if len(diff) else None,
                            known=sum(a is not None for a,b in flags),
                            same=sum(a==b for a,b in flags)))
    return dict(rows=rows,metrics=metrics,common=int(common.sum()),total=len(x),links=links,
                valid=nvalid, through=nthrough, repaired=int(sum(repair)))


def render(root):
    obj=summarize(root)
    audit=json.loads((root/'audit.json').read_text())
    shift=json.loads((root/'sensitivity.json').read_text())
    hw=json.loads((root/'hw/hardware.json').read_text())['held_file_pooled']
    real=json.loads((root/'real/summary.json').read_text())
    if (audit['counts']['links']!=obj['links'] or audit['counts']['served']!=obj['total']
            or audit['labels']['aligned']['agreed']!=obj['metrics'][1]['same']
            or shift['counts'][2]['retained']!=520 or shift['tasks']!=944):
        raise ValueError('inconsistent report sources')
    guard=json.loads((root/'guard.json').read_text())['summary']
    margin=json.loads((root/'margin.json').read_text())['stats']
    obj.update(guard=guard,margin=margin,audit={k:v for k,v in audit.items() if k!='rows'},
               stress={k:v for k,v in shift.items() if k!='rows'},hw=hw,
               real=real['methods']['shared_six_local'],repeat=real['split_half']['mae'])
    template=Path(__file__).with_suffix('.html.in').read_text()
    payload=json.dumps(obj,allow_nan=False,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    (root/'index.html').write_text(template.replace('__DATA__', payload))
    print(obj['total'],obj['metrics'])


if __name__=='__main__':
    render(Path(sys.argv[1]))
