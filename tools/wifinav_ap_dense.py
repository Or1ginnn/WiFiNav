"""Complete the two shortlisted 5 cm fields per task, preserving all sparse evidence."""
import argparse
from hashlib import sha256
from collections import defaultdict
from pathlib import Path
from time import monotonic

import numpy as np

import wifinav_ap_pool as pool
from wifinav_ap_extend import DRIVER, PILOT_VERSION, strong
import wifinav_task_ap as trial
from wifinav_task_ap_retry import metrics, PILOT
from wifinav_grid2 import checked, commit, digest, load, require, write
from wifinav_position import BASE, evaluator, scene, sources, tasks
from wifinav_swap_compare import PRE, SEGMENTS, check_pair, old

POOL='b17e3c062a7c59dd331e308c5703e07bc43454def1c88093bf3ff1f991de9bd3'
CODE=Path(__file__)


def build(root,p):
    dest=root/'dense'
    src=root/'sparse/rank2.json'
    ranking=load(src)
    assert ranking['pool']==POOL and set(ranking['picks'])==set(p['tasks'])
    jobs=defaultdict(list)
    for n,t in p['tasks'].items():
        r=ranking['scores'][n]
        entry=ranking['picks'][n]
        cap=48 if n in ranking['extra'] else 24
        assert list(r)==t['order'][:cap] and pool.select(r)==entry
        assert len(set(entry['hybrid']))==2
        for k in entry['hybrid']:
            jobs[k].append(n)
    cache=pool.Signals(root/'sparse',p)
    sizes={k:int(np.isnan(cache.field(k)[0]).sum()) for k in jobs}
    cache.conn.close()
    # Independent worker queues only share reads or append disjoint, verified blocks.
    parts=[[],[],[]]
    counts=[0]*3
    for k in sorted(jobs,key=lambda v:(-sizes[v],v)):
        idx=min(range(3),key=lambda j:(counts[j],len(parts[j]),j))
        parts[idx].append(k)
        counts[idx]+=sizes[k]
    assert sum(map(len,jobs.values()))==26
    dest.mkdir()
    write(dest/'plan.json',dict(pool=POOL,rank=digest(src),driver=digest(CODE),commit=commit(),
          jobs=jobs,missing=sizes,queues=parts,model_revision=None))
    print('dense',digest(dest/'plan.json'),len(jobs),'reused',sum(s==0 for s in sizes.values()),
          'missing',counts,flush=True)


def render(root,p,plan,part):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    initialize()
    cache=pool.Signals(root/'sparse',p)
    cache.grid=sources()[0]
    for name in plan['queues'][part]:
        cache.fill({name:list(range(p['jobs'][name]['n']))},'complete5')
    cache.conn.close()


def solve(root,p,plan,part):
    cache=pool.Signals(root/'sparse',p)
    grid=sources()[0]
    dest=root/'dense'
    pin=digest(dest/'plan.json')
    batch=pool.view20()
    for name in plan['queues'][part]:
        j=p['jobs'][name]
        db,u=cache.field(name)
        if not np.isfinite(db).all():
            print('pending',name)
            continue
        target=dest/(name+'.json')
        if target.exists():
            assert load(target)['plan']==pin
            continue
        start=monotonic()
        k=j['floor']
        prior=old(k)
        info=grid[k]
        g,f,mesh=scene(info)
        _,fid,rx=trial.inputs(PILOT/'screen',j,grid)
        assert mesh==j['mesh']==prior['mesh'] and len(db)==len(rx)
        ground=np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
        with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
            nodes,e=z['p'],z['edges']
        y,tol=g['floors'][fid]['y'],g['config']['floor_tolerance_m']
        solver=evaluator(f,y,tol,nodes,e,rx,db,u,checked(PRE/'base01/segments.so',SEGMENTS),floor_xyz=ground)
        ids={batch[int(n)]['row']:n for n in plan['jobs'][name]}
        src=[t for t in g['tasks'] if t['floor']==fid and str(t['source_row']) in ids]
        assert len(src)==len(ids)==len(plan['jobs'][name])
        rows={str(i):r for i,r in tasks(f,y,tol,nodes,e,src,solver)}
        for i,r in rows.items():
            r['number']=prior['rows'][i]['number']
        check_pair({i:prior['rows'][i] for i in ids},rows)
        options={}
        for i,r in rows.items():
            num=ids[i]
            t=batch[int(num)]
            assert t['id']==p['tasks'][num]['id']==k+':'+i and i in j['rows']
            m=metrics(r)
            for x in t['options']:
                if x['site']['xyz']==j['site']['xyz']:
                    assert x['metrics']==m
            options[num]=dict(r,arm='geometry',site=j['site'],metrics=m)
            print('5cm',num,name,strong(m),m.get('gap_m'),m.get('saved_m'),r['kind'],flush=True)
        h=sha256(db.tobytes()+u.tobytes()).hexdigest()
        write(target,dict(plan=pin,field=h,options=options,seconds=monotonic()-start))
    cache.conn.close()


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('action',choices=['build','render','solve'])
    cli.add_argument('root',type=Path)
    cli.add_argument('part',type=int,nargs='?',choices=range(3))
    a=cli.parse_args()
    root=a.root.resolve()
    require(__debug__ and root.parent==pool.PARENT and commit()==PILOT_VERSION and
            digest(trial.CODE)==DRIVER,'wrong diagnostics or code')
    p=load(checked(root/'sparse/pool.json',POOL))
    assert digest(pool.CODE)==p['driver']
    if a.action=='build':
        build(root,p)
        return
    m=load(root/'dense/plan.json')
    assert m['pool']==POOL and m['driver']==digest(CODE) and m['commit']==commit()
    checked(root/'sparse/rank2.json',m['rank'])
    assert a.part is not None
    (solve if a.action=='solve' else render)(root,p,m,a.part)


if __name__=='__main__':
    main()
