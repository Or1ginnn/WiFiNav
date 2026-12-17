"""Independent fixed-route sensitivity analysis. No replanning or AP selection."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import itertools
import math
from pathlib import Path
import sys

import numpy as np
from scipy.spatial.distance import pdist

from wifinav_grid2 import load, write, checked, commit, digest
from wifinav_nav2 import source
from wifinav_spatial import VAL, PIN, pieces, score
from wifinav_v2_routes import Field
from wifinav_val2_review import erase_loops, HALTED_FILES, HALTED_SUMMARY


def stretches(parts,db):
    p,ids,d=parts
    flags=db[ids]<-75
    return [(g[0],g[-1]+1,bool(k)) for k,group in itertools.groupby(range(len(ids)),key=lambda i:flags[i])
            for g in [list(group)]]


def measure(parts,db,recovery=.05):
    """Independent check by whole runs between weak intervals."""
    pts,ids,d=parts
    total=np.r_[0,np.cumsum(d)]
    start=None
    best=0.
    gaps=[]
    for a,b,weak in stretches(parts,db):
        if weak:
            if start is None:
                start=total[a]
            best=max(best,total[b]-start)
        elif start is not None and b<len(d):
            length=total[b]-total[a]
            if length+1e-10<recovery:
                continue
            samples=pts[a:b+1]
            if math.dist(samples[0],samples[-1])+1e-10>=recovery:
                start=None
                continue
            diameter=float(max(pdist(samples)))
            if diameter+1e-10>=recovery:
                start=None
            else:
                gap=dict(length=length,diameter=diameter,displacement=math.dist(samples[0],samples[-1]),
                         points=samples.tolist())
                v=np.diff(samples,axis=0)
                v=v[np.linalg.norm(v,axis=1)>1e-7]
                v=v/np.linalg.norm(v,axis=1)[:,None]
                gap['swing']=float(np.degrees(np.arccos(np.clip((v@v.T).min(),-1,1))))
                gaps.append(gap)
    return float(best),gaps


def check(job):
    key,rec,sha,radio=job
    dest=VAL/'navigation_cuda01'
    report=load(checked(dest/(key+'.json'),sha))
    g,coarse,prior=source('val',key,rec)
    path=VAL/'fields'/(key+'.npz')
    field=Field(path,dict(sha256=radio['sha']))
    with np.load(path) as z:
        mask=z['uncertain']
    rows=[]
    for task,r in zip(prior['tasks'],report['rows']):
        i=r['row']
        assert task['row']==i
        line=r['route']
        paths=[coarse['tasks'][str(i)]['local'],task['route'],line,erase_loops(r['path'],line)]
        row=dict(key=key,row=i,category=r['category'],repeated=r['repeated'],old=r['peaks'][2])
        for name,route in zip(('geometry','previous','current','simple'),paths):
            assert route[0]==line[0] and route[-1]==line[-1]
            data=pieces(np.array(route),field.tree)
            m=score(data,field.db,mask)
            best,gaps=measure(data,field.db)
            assert abs(best-m['peak'])<1.e-7
            rev=score(tuple(a[::-1] for a in data),field.db,mask)
            assert all(abs(rev[k]-m[k])<1e-7 for k in ['low','peak','high'])
            if name=='current' and m['low']>2 and row['old']<=2:
                assert gaps
                row['gaps']=gaps
                row['sensitivity']=[measure(data,field.db,v)[0] for v in [.03,.04,.05]]
            row[name]=m
        rows.append(row)
    return rows


def main(out):
    import hashlib
    import json
    out.mkdir()
    dest=VAL/'navigation_cuda01'
    checked(dest/'summary.json',HALTED_SUMMARY)
    files={p.stem:load(p)['sha'] for p in dest.glob('*.done')}
    assert hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==HALTED_FILES
    m=load(checked(VAL/'manifest.json',PIN))
    grid=load(checked(VAL/'grid.json',m['grid']))['floors']
    with ProcessPoolExecutor(12) as pool:
        rows=sum(pool.map(check,[(k,grid[k],files[k],m['files'][k]) for k in sorted(files)]),[])
    assert len(rows)==1000
    write(out/'detail.json',rows)
    counts={k:dict(Counter(r[k]['verdict'] for r in rows)) for k in ('geometry','previous','current','simple')}
    changed=[r for r in rows if 'gaps' in r]
    stats=dict(counts=counts,changes=len(changed),repeats=sum(r['repeated']>0 for r in changed),
               classes=dict(Counter(r['geometry']['verdict']+'_'+r['simple']['verdict'] for r in rows)),
               flips=[sum(r['sensitivity'][i]>2 for r in changed) for i in range(3)])
    write(out/'summary.json',dict(commit=commit(),source=HALTED_FILES,signal=PIN,stats=stats,
                                  detail=digest(out/'detail.json'),script=digest(Path(__file__))))
    print(stats)
    for r in changed:
        if not r['repeated']:
            print(r['key'],r['row'],[(round(g['length']*100,2),round(g['diameter']*100,2),
                  round(g['displacement']*100,2),round(g['swing'],1)) for g in r['gaps']])


if __name__=='__main__':
    main(Path(sys.argv[1]))
