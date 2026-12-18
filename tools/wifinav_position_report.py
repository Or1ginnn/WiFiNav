"""Package the read-only Val review on the server. Only assemble the HTML locally."""
from pathlib import Path
import csv
import sys
import json
from collections import Counter
import numpy as np
from wifinav_position import checked,digest,load,write,commit,BASE,sources,summary,pack,floor_map,SPEC
from wifinav_position_bound import SITES
from wifinav_position_sight import propose

A='9bc047878ae7833d526e418ce0c1f5c620d7d12c8d1b097a4e4869536da03f2d'
BOUND='c4f590179e2c00ffb8355f8a1492666f5636d241de52cf0acace1358b7fa1d43'


def grid_map(k,src):
    with np.load(checked(BASE/'fields'/(k+'.npz'),src['sha'])) as z:
        xy=z['xyz'][:,::2]
        grid=floor_map(xy)
        ij=np.rint((xy-grid['origin'])/.02).astype(int)[:,::-1]
        order=np.argsort(np.ravel_multi_index(tuple(ij.T),grid['shape']))
        db=z['clean'][order]
        assert np.isfinite(db).all() and np.max(abs(db))<327.
        u=z['uncertain'][order]
        grid.update(db=pack(np.rint(100*db).astype('<i2')),uncertain=pack(np.packbits(u)),
                    weak=pack(np.packbits(db<-75)),n=len(db),unstable=int(u.sum()))
    return grid


def export(root,sight,out):
    from wifinav_link_report import compact
    grid,signals=sources()
    records=load(checked(root/'sites01/sites.json',SITES))['floors']
    audit=load(checked(root/'base01/manifest.json',A))
    assert load(checked(root/'base01/plan.json',audit['plan']))['spec']==SPEC
    bounds=load(checked(root/'bound01.json',BOUND))
    assert bounds['source']==A and bounds['sites']==SITES
    geo=load(sight/'manifest.json')
    assert geo['sites']==SITES and set(geo['files'])=={k for k,v in records.items() if v['status']=='compare'}
    assert set(audit['files'])==set(grid)==set(records)
    out.mkdir()
    floors={}
    tasks=[]
    sites=[]
    for k,f in sorted(records.items()):
        rec=load(checked(root/'base01'/(k+'.json'),audit['files'][k]))
        assert rec['key']==k and rec['plan']==audit['plan'] and rec['field']==signals[k]['sha']
        points=f['points']
        assert grid[k]['ap']==points[0]['xyz'] and all(not p['failed'] for p in points)
        assert set(map(int,rec['rows']))==set(grid[k]['rows'])
        assert len({v['rank'] for v in points})==len(points)
        choice=0
        if k in geo['files']:
            proof=load(checked(sight/(k+'.json'),geo['files'][k]))
            assert proof['points']==points and len(proof['rounds'])==2
            choice=propose(points,proof['rounds'])
            assert choice==proof['priority']
            for j,item in enumerate(points):
                item['scores']=[v['scores'][j] for v in proof['rounds']]
        for j,item in enumerate(points):
            sites.append([k,f['group'],item['rank'],*item['xyz'],item['xyz'][1]+1.6,item['band'],
                       'original' if not j else 'inspect' if j==choice else 'candidate',
                       *[s[0] for s in item.get('scores',[[None],[None]])]])
        rows=rec['rows']
        for i,r in rows.items():
            a,b=r['base'],r['alt']
            assert a and bool(b)==(r['kind'] not in ['unknown','over'])
            if b:
                assert b['high']<=min(2.,a['high'])+1e-8 and b['verdict']=='pass'
                assert b['points'][::len(b['points'])-1]==a['points'][::len(a['points'])-1]
            r.pop('native')
            r['excluded']=bounds['floors'].get(k,{}).get(i,{}).get('excluded',False)
            for v in (a,b):
                if v:
                    v['points']=compact(v['points'])
            tasks.append([k,i,r['cat'],points[0]['rank'],r['kind'],r['reason'],r['material'],
                          r['obvious'],r['excluded'],a['verdict'],a['verdict']=='pass' or bool(b),
                          *[(v or {}).get(field) for v in (a,b) for field in ['length','exposed','high','cost']]])
        floors[k]=dict(group=f['group'],points=points,priority=choice,grid=grid_map(k,signals[k]),rows=rows)
    rows=[v for f in floors.values() for v in f['rows'].values()]
    fixed=[v for k,f in floors.items() if k not in geo['files'] for v in f['rows'].values()]
    assert len(tasks)==len(rows)==1000 and len(sites)==528 and len(floors)==75
    assert bounds['count']==sum(v['kind']=='unknown' for v in fixed)
    assert bounds['excluded']==sum(v['excluded'] for v in fixed)
    ceiling=len(rows)-len(fixed)+sum(v['material'] or (v['kind']=='unknown' and not v['excluded']) for v in fixed)
    report=dict(summary(rows),near=sum(v['base']['verdict']=='pass' for v in rows),
           rescue=sum(bool(v['alt']) and v['base']['verdict']=='fail' for v in rows),
           unresolved=Counter(v['reason'] for v in rows if v['reason']),fixed=summary(fixed),
           grid=sum(f['grid']['n'] for f in floors.values()),unstable=sum(f['grid']['unstable'] for f in floors.values()),
           priority=sum(bool(f['priority']) for f in floors.values()),excluded=bounds['excluded'],ceiling=ceiling,
           priority_tasks=sum(len(f['rows']) for f in floors.values() if f['priority']))
    for name,header,data in [('sites','floor trigger ap x ground_y z tx_y band role round1 round2',sites),
                 ('tasks','floor row category ap kind reason material strict excluded near_pass_state known_pass near_m near_weak_m near_high_m near_cost opt_m opt_weak_m opt_high_m opt_cost',tasks)]:
        with (out/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as file:
            w=csv.writer(file)
            w.writerow(header.split())
            w.writerows(data)
    write(out/'view.json',dict(report=report,floors=floors))
    write(out/'manifest.json',dict(commit=commit(),code=digest(Path(__file__)),original=A,sites=SITES,
          bound=BOUND,sight=digest(sight/'manifest.json'),report=report,
          files={n:digest(out/n) for n in ['view.json','tasks.csv','sites.csv']}))
    print(report,digest(out/'manifest.json'))


def local(path,pin):
    meta=load(checked(path/'manifest.json',pin))
    for file,h in meta['files'].items():
        checked(path/file,h)
    data=(path/'view.json').read_text(encoding='utf-8')
    page=Path(__file__).with_suffix('.html.in').read_text(encoding='utf-8')
    assert page.count('@@DATA@@')==1 and '<' not in data
    with (path/'index.html').open('x',encoding='utf-8') as file:
        file.write(page.replace('@@DATA@@',data))


if __name__=='__main__':
    if sys.argv[1]=='local':
        local(Path(sys.argv[2]),sys.argv[3])
    else:
        export(*map(Path,sys.argv[1:]))
