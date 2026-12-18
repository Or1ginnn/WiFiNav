"""Server: verify and pack paired evidence. Local: assemble one offline HTML."""
import csv
from collections import Counter
from pathlib import Path
import sys
import numpy as np
from wifinav_swap_compare import checked,digest,load,write,commit,PLAN,PRE,old,frozen,check_pair,SPEC
from wifinav_position import pack,summary
from wifinav_link_report import compact

EXPORT='75401fe9aab1535a17d919c6f8bf6bcb159e6efc9b5180eaad763dbc8ab0e2f9'


def counters(rows):
    return dict(summary(rows),near=sum(v['base']['verdict']=='pass' for v in rows),
          rescue=sum(bool(v['alt']) and v['base']['verdict']=='fail' for v in rows),
          feasible=sum(v['base']['verdict']=='pass' or bool(v['alt']) for v in rows),
          reasons=Counter(v['reason'] for v in rows if v['reason']))


def quality(a,b,better,scenes):
    # 500 is an aspiration only. Keep the initial 32 eligible floors as the denominator.
    assert a['n']==b['n']==1000
    diff=b['change']-a['change']
    met=diff>=50 and better>=16 and b['over']<=a['over'] and a['unknown']==b['unknown']==0
    return dict(delta=diff,improved=better,eligible=32,improved_scenes=scenes,
                goal=500,goal_met=b['material']>=500,other_checks=met)


def field(path,meta,a):
    with np.load(checked(path,meta['sha'])) as data:
        ij=np.rint((data['xyz'][:,::2]-a['origin'])/.02).astype(int)[:,::-1]
        ix=np.ravel_multi_index(tuple(ij.T),a['shape'])
        order=np.argsort(ix)
        db=data['clean'][order]
        u=data['uncertain'][order]
    import base64
    assert np.array_equal(ix[order],np.flatnonzero(np.unpackbits(np.frombuffer(base64.b64decode(a['mask']),np.uint8))))
    assert np.isfinite(db).all() and len(db)==a['n']==meta['n'] and u.sum()==meta['uncertain']
    assert np.max(abs(db))<3276
    return dict(db=pack(np.rint(db*10).astype('<i2')),uncertain=pack(np.packbits(u)),
          weak=pack(np.packbits(db<-75)),n=len(db),unstable=int(u.sum()))


def flatten(r):
    return [r['kind'],r['reason'],r['material'],r['obvious'],r['base']['verdict'],
            *[(v or {}).get(key) for v in (r['base'],r['alt']) for key in ['length','exposed','high','cost']]]


def prepare(root,comp,out):
    jobs=frozen(root)
    m=load(comp/'manifest.json')
    protocol=load(checked(comp/'protocol.json',m['protocol']))
    assert protocol['plan']==PLAN and protocol['spec']==SPEC and set(m['files'])=={j['key'] for j in jobs}
    original=PRE/'export02'
    prior=load(checked(original/'manifest.json',EXPORT))
    f=load(checked(original/'view.json',prior['files']['view.json']))['floors']
    excluded=[r for e in f.values() if not e['priority'] for r in e['rows'].values()]
    assert len(excluded)==650
    groups={}
    tasks=[]
    table=[]
    base,trial=[],[]
    scenes=Counter()
    total=unstable=recovered=0
    for j in sorted(jobs,key=lambda v:v['key']):
        k=j['key']
        a=f[k]
        g=a['grid']
        p=old(k)['rows']
        rec=load(checked(comp/(k+'.json'),m['files'][k]))
        assert rec['plan']==PLAN
        meta=load(checked(comp/(k+'.field.json'),rec['field']))
        assert meta['job']==j and meta['plan']==PLAN
        for start,h in meta['blocks'].items():
            folder=root/k/start
            evidence=load(checked(folder/'done.json',h))
            checked(folder/'rx.npz',evidence['sha'])
        total+=meta['n']
        recovered+=meta['recovered']
        unstable+=meta['uncertain']
        q=rec['rows']
        check_pair(p,q)
        assert a['priority'] and a['points'][a['priority']]['xyz']==j['site']['xyz']
        a1,b1=counters(list(p.values())),counters(list(q.values()))
        base.extend(p.values())
        trial.extend(q.values())
        scenes[k.split('.')[0]]+=b1['change']-a1['change']
        rows={}
        for i,v in p.items():
            t=q[i]
            tasks.append([k,i,v['cat'],j['prior']['rank'],j['site']['rank'],v['spl'],*flatten(v),*flatten(t)])
            for r in (v,t):
                r.pop('native')
                for c in ('base','alt'):
                    if r[c]:
                        r[c]['points']=compact(r[c]['points'])
            assert v['base']['points']==t['base']['points']
            rows[i]=[v,t]
        table.append([k,j['prior']['rank'],j['site']['rank'],*j['prior']['xyz'],*j['site']['xyz'],
             j['site']['distance'],len(p),*[r[t] for r in (a1,b1) for t in ('near','rescue','material','change','over','unknown')]])
        groups[k]=dict(sites=[j['prior'],j['site']],a=g,b=field(comp/(k+'.npz'),meta,g),
                         stats=[a1,b1],rows=rows)
    assert len(base)==len(trial)==350 and total==2582805
    pair=[counters(z) for z in (base,trial)]
    full=[counters(z+excluded) for z in (base,trial)]
    better=sum(x['stats'][1]['change']>x['stats'][0]['change'] for x in groups.values())
    report=dict(pair=pair,full=full,quality=quality(*full,better,sum(v>0 for v in scenes.values())),
        total=total,unstable=unstable,recovered=recovered,scenes=dict(scenes),
        transitions={k:dict(gained=sum(not a[k] and b[k] for a,b in zip(base,trial)),
                            lost=sum(a[k] and not b[k] for a,b in zip(base,trial))) for k in ('material','obvious')})
    out.mkdir()
    for name,hdr,cols,data in [
        ('tasks','floor row category old_AP new_AP spl_m','kind reason material strict near_state near_m near_weak_m near_peak_m near_cost opt_m opt_weak_m opt_peak_m opt_cost',tasks),
        ('floors','floor old_AP new_AP old_x old_ground_y old_z new_x new_ground_y new_z moved_m tasks','near rescue material strict over unknown',table)]:
        with (out/(name+'.csv')).open('x',encoding='utf-8-sig',newline='') as fh:
            wr=csv.writer(fh)
            wr.writerow(hdr.split()+[arm+'_'+c for arm in ('a','b') for c in cols.split()])
            wr.writerows(data)
    write(out/'view.json',dict(report=report,floors=groups))
    write(out/'manifest.json',dict(plan=PLAN,original=EXPORT,compare=digest(comp/'manifest.json'),commit=commit(),
          code=digest(Path(__file__)),report=report,files={n:digest(out/n) for n in ['view.json','tasks.csv','floors.csv']}))
    print(digest(out/'manifest.json'),report,flush=True)


def local(path,pin):
    m=load(checked(path/'manifest.json',pin))
    for n,h in m['files'].items():
        checked(path/n,h)
    data=(path/'view.json').read_text(encoding='utf-8')
    page=Path(__file__).with_suffix('.html.in').read_text(encoding='utf-8')
    assert page.count('@@DATA@@')==1 and '<' not in data
    with (path/'index.html').open('x',encoding='utf-8') as fh:
        fh.write(page.replace('@@DATA@@',data))


if __name__=='__main__':
    if sys.argv[1]=='local':
        local(Path(sys.argv[2]),sys.argv[3])
    else:
        prepare(*map(Path,sys.argv[1:]))
