"""Test the release gate against immutable archived routes. No release, no solver run."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import json
import sys

import numpy as np

from wifinav_grid2 import checked, load, digest, write, commit, ROOT
from wifinav_spatial import VAL, PIN, pieces
from wifinav_reference_guard import bend_peak
from wifinav_v2_routes import Field
from wifinav_grid2_pipeline import audit_saved_rows, spatial_pins

COMPARE='b1e5026accbbb8bcd51271da6ff483dd95ff3179925122bc45871422c9e9d66a'


def check(job):
    # The archived CUDA jobs used canonical CPU chord orientation for final verification.
    from wifinav_chords import install
    install(None)
    key,info,sha,compare=job
    base=VAL/'navigation_cuda01'
    stamp=load(base/(key+'.done'))
    doc=load(checked(base/(key+'.json'),stamp['sha']))
    g=load(checked(ROOT/info['geometry'],info['sha']))
    raw={t['source_row']:t for t in g['tasks'] if t['floor']==key.split('.')[1]}
    filename=VAL/'fields'/(key+'.npz')
    field=Field(filename,dict(sha256=sha))
    with np.load(filename) as data:
        mask=data['uncertain']
    results=[]
    for r in doc['rows']:
        idx=r['row']
        previous=compare[idx]
        parts=pieces(np.array(r['route']),field.tree)
        bend=bend_peak(parts,field.db)
        low,high=([bend_peak(parts,np.where(mask,db,field.db)) for db in (-60.,-90.)]
                  if mask[parts[1]].any() else [bend,bend])
        assert low<=bend+1e-8 and bend<=high+1e-8 and high<=previous['current']['high']+1e-8
        try:
            audit_saved_rows(field,filename,raw,[r])
        except ValueError as e:
            if str(e) not in ('repeated or missing route node','repeated route coordinate',
                    'ambiguous spatial feasibility','spatial recovery changes route feasibility',
                    'spatial peak exceeds solver bound'):
                raise
            reason=str(e)
        else:
            assert r['spatial']==previous['current']
            reason='consistent'
        usable=[(previous[k]['length'],k) for k in ('geometry','previous','simple')
                if previous[k]['verdict']=='pass']
        results.append(dict(key=key,row=idx,reason=reason,bend=bend,bend_low=low,bend_high=high,
                         available=min(usable)[1] if usable else None))
    return results


def main(out):
    out.mkdir()
    m=load(checked(VAL/'manifest.json',PIN))
    grid=load(checked(VAL/'grid.json',m['grid']))['floors']
    saved=load(checked(out.parent/'compare01/detail.json',COMPARE))
    refs={(t['key'],t['row']):t for t in saved}
    with ProcessPoolExecutor(10) as pool:
        rows=sum(pool.map(check,[(k,v,m['files'][k]['sha'],{i:refs[k,i] for i in v['rows']})
                                 for k,v in grid.items()]),[])
    assert len(rows)==len(refs)==1000
    changed=[r for r in rows if 'gaps' in refs[r['key'],r['row']]]
    report=dict(commit=commit(),pins=spatial_pins(),inputs=COMPARE,signal=PIN,
        reasons=dict(Counter(r['reason'] for r in rows)),
        alternative=dict(Counter(r['available'] or 'none' for r in rows)),
        bend_pass=sum(r['bend_high']<=2 for r in rows),
        bend_switches=sum(r['bend_high']<=2 for r in changed),
        bend_uncertain=sum(r['bend_low']<=2<r['bend_high'] for r in rows))
    write(out/'rows.json',rows)
    write(out/'summary.json',dict(report,rows=digest(out/'rows.json')))
    print(report)


if __name__=='__main__':
    main(Path(sys.argv[1]))
