"""Read-only A inventory and paired release guard. Never rank sites on Val."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree

from wifinav_dense_report import profile
from wifinav_grid2 import ROOT,checked,load,write,digest,commit
from wifinav_spatial import VAL,PIN,pieces
from wifinav_recovery import score,METRIC
from wifinav_trade import SRC,FIRST,SPEC,TIE,field,read,NAV,FULL,inputs,evaluate,classify,obstacles
from wifinav_retest_assess import gate
from wifinav_v2_routes import Field

RUN='77a1f897d9130cddfb90064acff4c7f23fa54a3985a0e16bff2964c8f62df41f'


def summary(rows):
    c=Counter(v['kind'] for v in rows)
    return dict(n=len(rows),kinds=c,over=c['over'],unknown=c['unknown'],
                material=sum(v['material'] for v in rows),
                change=sum(v['obvious'] for v in rows),
                longer=sum(v['alt'] is not None and v['alt']['length']>v['base']['length']+TIE for v in rows),
                saved_half=sum(v['alt'] is not None and v['base']['exposed']-v['alt']['exposed']>=.5 for v in rows))


def release(panel,layout_a,layout_b,eligible,potential,pending):
    """panel[key] = fixed task IDs. Each layout[key] = {site, rows}.
    Only for paired, independently audited results after sites are frozen.
    Missing outcomes must be explicit unknown rows. Not a siting objective.
    """
    if not panel or set(panel)!=set(layout_a) or set(panel)!=set(layout_b) or not set(eligible)<=set(panel):
        raise ValueError('floor mismatch')
    improved=0
    paired=[[],[]]
    for key,ids in panel.items():
        a,b=layout_a[key],layout_b[key]
        if not ids or len(set(ids))!=len(ids) or set(ids)!=set(a['rows']) or set(ids)!=set(b['rows']):
            raise ValueError('task mismatch')
        if key not in eligible and a['site']!=b['site']:
            raise ValueError('unexpected relocation')
        if a['site']==b['site'] and a['rows']!=b['rows']:
            raise ValueError('unchanged site must replay identically')
        for i,v in enumerate((a,b)):
            for r in v['rows'].values():
                if r['kind'] not in ('same','local','separated','channel','over','unknown'):
                    raise ValueError('missing verdict')
                if r['obvious'] and r['kind']!='channel' or r['material'] and r['kind'] not in ('channel','separated'):
                    raise ValueError('unqualified credit')
                paired[i].append(r)
        improved+=sum(r['obvious'] for r in b['rows'].values())>sum(r['obvious'] for r in a['rows'].values())
    x,y=map(summary,paired)
    result=gate(x,y,len(set(eligible)),improved,potential,pending)
    required=(x['n']+1)//2
    return dict(plan=result,a=x,b=y,required_material=required,
                passed=result['passed'] and y['material']>=required)


def inventory_floor(job):
    key,rec,sha=job
    g=load(checked(ROOT/rec['geometry'],rec['sha']))
    file=VAL/'fields'/(key+'.npz')
    f=Field(file,dict(sha256=sha))
    with np.load(file) as z:
        u=z['uncertain']
    rows=[]
    for t in g['tasks']:
        if t['floor']!=key.split('.')[1]:
            continue
        p=np.asarray(t['native'])
        part=pieces(p,f.tree)
        v=score(part,f.db,u)
        assert abs(v['peak']-score(tuple(a[::-1] for a in part),f.db,u)['peak'])<TIE
        rows.append(dict(key=key,row=t['source_row'],unknown=bool(u[part[1]].any()),**v))
    assert set(r['row'] for r in rows)==set(rec['rows'])
    return rows


def inventory(out):
    m=load(checked(VAL/'manifest.json',PIN))
    grid=load(checked(VAL/'grid.json',m['grid']))['floors']
    assert len(grid)==75 and set(m['files'])==set(grid)
    with ProcessPoolExecutor(6) as pool:
        rows=sum(pool.map(inventory_floor,[(k,v,m['files'][k]['sha']) for k,v in grid.items()]),[])
    assert len(rows)==len({(r['key'],r['row']) for r in rows})==1000
    known=[r for r in rows if not r['unknown']]
    counts=dict(n=len(rows),floors=len(grid),unknown=len(rows)-len(known),
                zero=sum(r['exposed']==0 for r in known),
                exposed_half=sum(r['exposed']>=.5 for r in known),
                over=sum(r['peak']>2+1.e-9 for r in known),
                margin=sum(r['peak']>2.05 for r in known))
    print(counts)
    write(out,dict(signal=PIN,metric=METRIC,commit=commit(),counts=counts,rows=rows))


def profiles(folder,out):
    manifest=load(checked(folder/'manifest.json',RUN))
    meta=load(checked(folder/'protocol.json',manifest['protocol']))
    assert meta['nav']==NAV and meta['radio']==FULL and meta['spec']==SPEC
    c,z=read(SRC,FIRST)
    p=z['p']
    tree=cKDTree(z['xyz'][:,::2])
    origin=tree.data.min(axis=0)
    rc=np.rint((tree.data-origin)/.02).astype(int)[:,::-1]
    mask=np.zeros(rc.max(axis=0)+1,bool)
    mask[tuple(rc.T)]=True
    centers=obstacles(mask,origin)
    opts={}
    for job in inputs(FIRST)[-1]:
        j=job['j']
        doc=load(checked(folder/f'ap{j}.json',manifest['files'][str(j)]))
        db,u,h=field(SRC,job,z)
        assert doc['blocks']==list(h) and doc['job']==job and set(doc['rows'])==set(c['paths'])
        stats=summary(list(doc['rows'].values()))
        opts[j]=dict(stats=stats,rows={})
        for i,r in doc['rows'].items():
            a,b=r['base'],r['alt']
            assert a['line']==c['paths'][i]['line'] and b is not None
            for v in (a,b):
                assert v==evaluate(p,v['line'],tree,db,u)
            status=r['kind']
            if status!='same':
                assert dict(base=a,alt=b,**classify(p,centers,a,b))==r
                assert b['cost']<a['cost']-TIE and b['high']<=min(2.,a['high'])+1.e-9
            else:
                assert b==a
            opts[j]['rows'][i]=dict(kind=status,material=r['material'],span=r.get('span',0),
                base=a['exposed'],alt=b['exposed'],costs=[a['cost'],b['cost']],
                blue=profile(b,p,tree,db,u) if status!='same' else None)
        print(j,stats)
    write(out,dict(run=RUN,key=FIRST,commit=commit(),options=opts))


if __name__=='__main__':
    path=Path(sys.argv[1])
    path.mkdir()
    inventory(path/'inventory.json')
    profiles(Path(sys.argv[2]),path/'profiles.json')
    for f in sorted(path.glob('*.json')):
        print(f,digest(f))
