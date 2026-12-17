"""Independent probe selection, then descriptive replays on fixed Train tasks."""
from pathlib import Path
import sys
import numpy as np
from wifinav_hand import SOURCE,PIN,BATCH,PLAN,SECOND,STRUCT,KEEP,PICKS
from wifinav_grid2 import checked,load,digest,write,commit
from wifinav_dense_radio import inputs
from wifinav_site import part
from wifinav_site_report import floor_map,pack,line
from wifinav_retest_radio import read
from wifinav_retest_assess import data
from wifinav_trade_sites import compare,stats,select
from wifinav_trade_review import summary,release
from wifinav_trade import SPEC,price,offset
from wifinav_recovery import score

HAND='ce9617c9383009633fddc841b1060efe0f98af8f0aac907a4dec974b184efe3b'
MODES=('original','auto','first','retained')


def fields(root):
    batches=[(SOURCE,PIN),(BATCH,PLAN),(SECOND,STRUCT),(root,HAND)]
    configs=[load(checked(f/'fresh/plan.json',sha)) for f,sha in batches]
    sha=configs[0]['geo']
    assert all(c['geo']==sha for c in configs)
    keys=load(checked(SOURCE/'geo/manifest.json',sha))['files']
    assert set(keys)==set(KEEP)|set(PICKS)
    for key in keys:
        info,z=read(SOURCE/'geo',key)
        pool={}
        for (folder,pin),cfg in zip(batches,configs):
            for i,j in enumerate(cfg['jobs']):
                if j['key']!=key or (folder==SOURCE and j['j']!=0):
                    continue
                meta=load(folder/'fresh'/str(i)/'done.json')
                assert meta['site']==j['site'] and meta['commit']==cfg['commit'] and meta['code']==cfg['code']
                files={}
                (db,mask),_,_=data(folder,'fresh',i,z,files,plan_pin=pin)
                assert np.isfinite(db[np.unique(z['ids'])]).all()
                name={SOURCE:'original',BATCH:'mesh',SECOND:'auto'}.get(folder,'h'+str(j['site']['index']))
                assert name not in pool
                pool[name]=(dict(job=j,pin=pin,receipt=files[i]),db,mask)
        order=['original']
        if key in PICKS:
            order+=['mesh','auto']+['h'+str(i) for i,_ in PICKS[key]]
        assert set(order)==set(pool)
        yield key,info,z,{s:pool[s] for s in order}


def selections(key,tests):
    # Trials include first hand nomination even when it fails the adoption rule.
    hand=['original']+['h'+str(i) for i,_ in PICKS.get(key,[])]
    j=select({i:tests[name] for i,name in enumerate(hand)})
    return dict(zip(MODES,('original','auto' if key in PICKS else 'original',
                           hand[1] if key in PICKS else 'original',hand[j])))


def freeze(root,out):
    out.mkdir()
    screens={}
    for key,info,z,pool in fields(root):
        tests={name:stats([compare(group,z,db,u) for group in info['probes']])
               for name,(_,db,u) in pool.items()}
        screens[key]=dict(tests=tests,selected=selections(key,tests),
                          receipts={k:r[0] for k,r in pool.items()})
        print(key,screens[key]['selected'],flush=True)
    write(out/'selection.json',dict(commit=commit(),hand=HAND,screens=screens))


def display(group,z,db,u):
    row=compare(group,z,db,u)
    def check(e):
        p,d,ix=part(z,e)
        v=score((p,ix,d),db,u)
        return dict(v,cost=price(zip(db[ix],d)),uncertain=bool(u[ix].any()))
    values=[check(e) for e in group]
    assert row['base']==values[0]
    pick=None
    if row['alt'] is not None:
        pick=values.index(row['alt'])
        if pick:
            a=part(z,group[0])[0]
            b=part(z,group[pick])[0]
            assert abs(offset(a,b)[0]-row['span'])<1.e-7
            assert group[pick]['islands']==row['islands']
        else:
            assert row['kind']=='same'
    return row,dict(kind=row['kind'],material=row['material'],change=row['obvious'],pick=pick,
                    paths=[{k:v[k] for k in ('length','low','high','exposed','uncertain')} for v in values])


def assess(root,out):
    frozen=load(out/'selection.json')
    assert frozen['hand']==HAND and frozen['commit']==commit()
    panel={}
    layouts={k:{} for k in MODES}
    pending=dict.fromkeys(MODES,0)
    floors=[]
    potential=0
    for key,info,z,pool in fields(root):
        f=frozen['screens'][key]
        assert f['receipts']=={k:r[0] for k,r in pool.items()}
        _,g,fid,_=inputs(key)
        source={t['source_row']:t for t in g['tasks'] if t['floor']==fid}
        panel[key]=[t['row'] for t in info['rows']]
        assert set(source)==set(panel[key]) and len(source)==len(panel[key])
        ids=np.unique(z['ids'])
        rx=pack(np.rint(z['rx'][ids,::2]*1000).astype('<i4'))
        tasks=[]
        for t in info['rows']:
            i,group=t['row'],t['lines']
            assert all(np.allclose(part(z,e)[0][[0,-1]],np.array(source[i]['native'])[[0,-1],::2],rtol=0,atol=1.e-5) for e in group)
            channel=any(e['islands'] for e in group[1:])
            potential+=int(channel and key in PICKS and part(z,group[0])[1].sum()>2.05)
            tasks.append(dict(id=i,cat=source[i]['category'],channel=channel,
                              lines=[line(z,e) for e in group],cross=[bool(e['islands']) for e in group]))
        sites={}
        for name,(receipt,db,u) in pool.items():
            rows,details=zip(*(display(t['lines'],z,db,u) for t in info['rows']))
            site=receipt['job']['site']
            sites[name]=dict(**site,db=pack(db[ids].astype('<f4')),mask=pack(u[ids].astype('u1')),
                             rows=details,summary=summary(rows),probe=f['tests'][name],
                             label=dict(PICKS.get(key,[])).get(site['index'],name))
            for mode,pick in f['selected'].items():
                if name==pick:
                    layouts[mode][key]=dict(site=site['index'],rows=dict(zip(panel[key],rows)))
        for mode,name in f['selected'].items():
            pending[mode]+=sum(f['tests'][s]['unknown'] for s in {'original',name})
        floors.append(dict(key=key,grid=floor_map(z['ground']),rx=rx,tasks=tasks,sites=sites,
                           control=KEEP.get(key),selected=f['selected']))
    assert sum(map(len,panel.values()))==488
    reports={mode:release(panel,layouts['original'],layout,set(PICKS),potential,pending[mode])
             for mode,layout in layouts.items()}
    write(out/'review.json',dict(selection=digest(out/'selection.json'),commit=commit(),
          radio=HAND,spec=dict(SPEC,grid_m=.1),reports=reports,floors=floors))
    for mode,r in reports.items():
        print(mode,r['b'],r['plan'])
    print(digest(out/'review.json'))


if __name__=='__main__':
    root,out=map(Path,sys.argv[1:])
    freeze(root,out)
    assess(root,out)
