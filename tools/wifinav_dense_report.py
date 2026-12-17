"""Export checked Train map diagnostics. Render a self-contained report locally."""
from collections import Counter
import json
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree

import wifinav_dense_check as audit
from wifinav_dense_examples import NAV,read
from wifinav_dense_radio import FIRST, SOURCE
from wifinav_dense_paths import REPORT
from wifinav_grid2 import checked,commit,digest,load,write
from wifinav_site_report import floor_map,pack
from wifinav_spatial import pieces


def profile(values,points,tree,db,mask):
    p=points[values['line']]
    a,ix,d=pieces(p,tree)
    assert abs(values['length']-d.sum())<1.e-7 and np.isfinite(db[ix]).all()
    return dict(length=values['length'],low=values['low'],high=values['high'],
                minimum=values['min_db'],uncertain=values['uncertain'],
                points=pack(np.rint(p[:,::2]*10000).astype('<i4')),
                arc=pack(np.r_[0.,np.linalg.norm(np.diff(p,axis=0),axis=1).cumsum()].astype('<f4')),
                end=pack(d.cumsum().astype('<f4')),db=pack(db[ix].astype('<f4')),
                unknown=pack(mask[ix].astype('u1')))


def export(root,out,*passes):
    assert not out.exists()
    prior=load(checked(SOURCE/'map02.json',REPORT))
    full=root/'check'
    examples=full/'examples.json'
    extra=load(examples)
    code=digest(Path(audit.__file__))
    assert extra['plan']==audit.EXAMPLES and extra['code']==code and extra['nav']==NAV
    receipts={'examples':digest(examples)}
    history=[]
    for tag in passes:
        folder=root/tag
        result=load(folder/'summary.json')
        plan=load(checked(folder/'plan.json',result['plan']))
        assert plan['examples']==receipts['examples'] and plan['extra']==[digest(t/'summary.json') for t in history]
        receipts[tag]=digest(folder/'summary.json')
        history.append(folder)
    floors=[]
    totals=[Counter(),Counter()]
    for old in prior['floors']:
        key=old['key']
        main=key==FIRST
        c,z=read(root,key)
        tree=cKDTree(z['xyz'][:,::2])
        f=dict(key=key,grid=floor_map(z['xyz'][:,::2]),options=[],full=main)
        for job,o in zip(c['jobs'],old['options']):
            j=job['j']
            assert j==o['j'] and job['site']['xyz']==old['site'][j]['xyz']
            item=dict(j=j,xyz=job['site']['xyz'],pairs=[],prior=o['pair']['id'],
                      old=[p['length'] for p in o['pair']['paths']])
            if main:
                path=full/(str(j)+'.json')
                results=load(path)
                receipts[str(j)]=digest(path)
                db,mask,hashes=audit.field(root,job,z)
                assert results['job']==job and results['plan']==audit.FULL and results['nav']==NAV
                assert results['inputs']==list(hashes) and results['code']==code
                assert set(results['results'])==set(c['paths'])
                rows=results['results']
                item.update(db=pack(db.astype('<f4')),unknown=pack(mask.astype('u1')),
                            uncertain=int(mask.sum()),size=len(db))
            else:
                (i,r),=[(i,r) for i,r in enumerate(extra['results']) if r['job']==job]
                record=load(checked(root/'examples/plan.json',audit.EXAMPLES))['jobs'][i]
                v,m,h=audit.block(root/'examples'/str(i),audit.EXAMPLES,dict(record=record))
                assert h==r['sha'] and int(r['pair'])==item['prior'] and record['job']==job
                db=np.full(len(z['p']),np.nan)
                mask=np.ones(len(z['p']),bool)
                ix=c['paths'][r['pair']]['rx']
                db[ix],mask[ix]=v,m
                if r['state']=='pending' and history:
                    from wifinav_dense_bound import evidence
                    trials=[t for t in history if str(i) in load(t/'plan.json')['jobs']]
                    assert trials and trials[0]==history[0]
                    row,_,db,mask=evidence(root,i,trials)
                    assert row==r
                    item['checks']=[]
                    for folder in history:
                        record=load(folder/'summary.json')['cases'].get(str(i))
                        if not record or 'route' not in record:
                            continue
                        route=record['route']
                        actual=audit.measure(z['p'],route['line'],tree,db,mask)
                        assert actual==route
                        item['checks'].append([route['length'],route['low'],route['high']])
                        if record['state']=='pass':
                            assert route['line'][0]==r['base']['line'][0] and route['line'][-1]==r['base']['line'][-1]
                            r=dict(r,state='change',blue=route)
                            break
                    item.update(size=int(np.isfinite(db).sum()),uncertain=int(mask[np.isfinite(db)].sum()))
                rows={r['pair']:r}
                item.update(size=len(ix),uncertain=int(m.sum()))
            for n,r in rows.items():
                geo=r['base']
                assert geo['line']==c['paths'][n]['line']
                assert (r['state']=='same')==(geo['high']<=2+1.e-9)
                if r['state']=='same':
                    assert r['blue']==geo
                elif r['state']=='change':
                    assert geo['low']>2 and r['blue']['high']<=2+1.e-9
                else:
                    assert r['blue'] is None
                base=profile(geo,z['p'],tree,db,mask)
                blue=profile(r['blue'],z['p'],tree,db,mask) if r['state']=='change' else None
                gap=None
                if blue:
                    xy=z['p'][geo['line'],:][:,::2]
                    candidate=z['p'][r['blue']['line'],:][:,::2]
                    d=cKDTree(xy).query(candidate)[0]
                    gap=dict(m=float(d.max()),center=candidate[d.argmax()].tolist())
                item['pairs'].append(dict(id=int(n),state=r['state'],base=base,blue=blue,gap=gap))
                totals[int(not main)][r['state']]+=1
            f['options'].append(item)
        assert len(f['options'])==len(old['options'])
        floors.append(f)
    assert [sum(t.values()) for t in totals]==[504,24] and len(floors)==10
    write(out,dict(commit=commit(),nav=NAV,receipts=receipts,floors=floors,totals=totals))
    print(totals,digest(out))


def render(src,out):
    template=Path(__file__).with_suffix('.html').read_text(encoding='utf8')
    assert not out.exists() and template.count('@@DATA@@')==1
    data=src.read_text(encoding='utf8')
    assert len(json.loads(data)['floors'])==10
    out.write_text(template.replace('@@DATA@@',data.replace('</','<\\/')),encoding='utf8')


if __name__=='__main__':
    {'export':export,'render':render}[sys.argv[1]](Path(sys.argv[2]),Path(sys.argv[3]),*sys.argv[4:])
