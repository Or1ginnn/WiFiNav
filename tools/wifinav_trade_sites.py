"""Fixed-library feasibility check only. Sparse proposals never authorize Val."""
from pathlib import Path
import sys
import numpy as np
from wifinav_dense_radio import SOURCE
from wifinav_site_audit import verify_plan,PLAN,read,data,part
from wifinav_trade_review import release,summary,commit,digest,write
from wifinav_trade import price,offset,TIE,SPEC
from wifinav_recovery import score,EPS


def compare(group,z,db,mask):
    def value(e):
        p,d,ix=part(z,e)
        a=score((p,ix,d),db,mask)
        a.update(cost=price(zip(db[ix],d)),uncertain=bool(mask[ix].any()))
        return a,p
    base,p=value(group[0])
    def result(kind,alt=None,**kw):
        return dict(kind=kind,base=base,alt=alt,obvious=False,material=False,**kw)
    if base['uncertain']:
        return result('unknown')
    if base['exposed']==0:
        return result('same',base)
    cap=min(2.,base['high'])
    opts=[]
    for e in group:
        v,q=value(e)
        if not np.allclose(q[[0,-1]],p[[0,-1]],atol=1.e-5,rtol=0):
            raise ValueError('unpaired routes')
        if v['low']<=cap+EPS:
            opts.append((e,v,q))
    known=[(e,v,q) for e,v,q in opts if not v['uncertain']]
    if not known:
        return result('unknown' if opts else 'over')
    e,v,q=min(known,key=lambda item:item[1]['cost'])
    if any(x['uncertain'] for _,x,_ in opts):
        return result('unknown')
    if base['high']<=2.+EPS and v['cost']>=base['cost']-TIE:
        return result('same',base)
    if v['length']<base['length']-TIE or len(set(map(tuple,q)))!=len(q):
        return result('unknown')
    span,_=offset(p,q)
    separate=span>=1.
    channel=separate and bool(e['islands'])
    rescue=base['low']>2.05 and v['high']<=1.95
    benefit=rescue or base['exposed']-v['exposed']>=.5 or base['low']-v['high']>=.5
    return dict(kind='channel' if channel else 'separated' if separate else 'local',
                base=base,alt=v,obvious=channel and rescue,islands=e['islands'],span=span,
                material=separate and v['length']>base['length']+TIE and benefit)


def stats(rows):
    s=summary(rows)
    channels=[r for r in rows if r['obvious']]
    s.update(groups=len({i for r in channels for i in r['islands']}),
             extra=float(np.median([r['alt']['length']-r['base']['length'] for r in channels])) if channels else None)
    return s


def select(reports):
    a=reports[0]
    eligible=[j for j,s in reports.items() if s['over']<=a['over'] and s['unknown']<=a['unknown']
              and s['change']>a['change'] and s['groups']>=a['groups'] and s['material']>a['material']]
    def order(j):
        r=reports[j]
        return -r['groups'],-r['change'],-r['material'],r['extra'],j
    return min(eligible,key=order) if eligible else 0


def main(out):
    out.mkdir()
    plan=verify_plan(SOURCE)
    files={}
    choices={}
    eligible=set()
    for i,job in enumerate(plan['jobs']):
        k,j=job['key'],job['j']
        info,z=read(SOURCE/'geo',k)
        (db,mask),_,_=data(SOURCE,'fresh',i,z,files,plan_pin=PLAN)
        rows=[compare(group,z,db,mask) for group in info['probes']]
        choices.setdefault(k,{})[j]=stats(rows)
        if j and any(e['islands'] for group in info['probes'] for e in group[1:]):
            eligible.add(k)
    sites={k:select(r) for k,r in choices.items()}
    write(out/'sites.json',dict(commit=commit(),spec=SPEC,source=PLAN,files=files,choices=choices,sites=sites))
    print(sites,flush=True)
    # Evaluate the fixed choices only. No task results in select().
    a,b,panel={},{},{}
    potential=available=0
    for k,j in sites.items():
        info,z=read(SOURCE/'geo',k)
        panel[k]=[t['row'] for t in info['rows']]
        for t in info['rows']:
            g=t['lines']
            available+=len(g)>1
            potential+=k in eligible and part(z,g[0])[1].sum()>2.05 and any(e['islands'] for e in g[1:])
        for dest,n in [(a,0),(b,j)]:
            if dest is b and not n:
                b[k]=a[k]
                continue
            i,=[i for i,job in enumerate(plan['jobs']) if job['key']==k and job['j']==n]
            (db,mask),_,_=data(SOURCE,'fresh',i,z,files,plan_pin=PLAN)
            dest[k]=dict(site=n,rows={t['row']:compare(t['lines'],z,db,mask) for t in info['rows']})
    pending=sum(choices[k][n]['unknown'] for k,j in sites.items() for n in {0,j})
    result=release(panel,a,b,eligible,int(potential),pending)
    assert result['a']['n']==488
    write(out/'tasks.json',dict(a=a,b=b))
    write(out/'summary.json',dict(result=result,available=available,sites=digest(out/'sites.json'),
                                  rows=digest(out/'tasks.json'),sparse_only=True))
    print(result,available,digest(out/'summary.json'))


if __name__=='__main__':
    main(Path(sys.argv[1]))
